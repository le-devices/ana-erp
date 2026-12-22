%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Administration of the government channel (spec 072): certificates (T-072-01, T-072-02), services and transmissions.
%%
%% Loading a certificate (CA-072-02): the file is read in the core with its password; a wrong password, an expired
%% certificate or a holder that is not the company (nor the attorney informed) is refused and nothing is stored but the
%% refusal. A good one enters as "testing", encrypted by the vault, and makes a status consultation on each active
%% service of the obligations it covers: all answered → it becomes "active" and the previous one of the same holder
%% "replaced"; otherwise it stays "testing" with the reason, and the current one goes on.
-module(ana_gov_admin).
-export([certificates/0, load_certificate/2, test_certificate/2, revoke_certificate/3,
         services/0, save_service/3, transmissions/1, error_text/1]).

certificates() ->
    ana_db:rows("SELECT id, holder, document, document_kind, issuer, serial, not_before, not_after, sha256, chain_size, "
                "  obligations, status, status_reason, loaded_by, loaded_at, tested_at, activated_at, replaced_at, "
                "  (not_after::date - current_date) AS days_left "
                "FROM gov.certificate ORDER BY (status = 'active') DESC, loaded_at DESC LIMIT 100", []).

%% Body: file (base64 of the .pfx/.p12), password, obligations (optional list), attorney_cpf (for an e-CPF of an
%% attorney of the company).
load_certificate(B, #{username := Who}) ->
    case ana_vault:enabled() of
        false -> {error, <<"cofre desligado: defina ANA_MASTER_KEY (32 bytes em base64) em todos os nós"/utf8>>};
        true ->
            Pass = case maps:get(<<"password">>, B, <<>>) of P when is_binary(P) -> P; _ -> <<>> end,
            Obligations = [O || O <- case maps:get(<<"obligations">>, B, []) of L when is_list(L) -> L; _ -> [] end,
                                is_binary(O), re:run(O, "^[a-z][a-z0-9_]{1,40}$") =/= nomatch],
            case decode(maps:get(<<"file">>, B, null)) of
                error -> {error, <<"envie o arquivo do certificado (.pfx ou .p12)"/utf8>>};
                {ok, Pfx} ->
                    case check(Pfx, Pass, maps:get(<<"attorney_cpf">>, B, null)) of
                        {error, Why} ->
                            refused(Who, Why, Pfx),
                            {error, error_text(Why)};
                        {ok, Info, ChainSize} -> store(Pfx, Pass, Info, ChainSize, Obligations, Who)
                    end
            end
    end.

decode(B) when is_binary(B), byte_size(B) > 0, byte_size(B) < 200000 ->
    try {ok, base64:decode(B)} catch _:_ -> error end;
decode(_) -> error.

check(Pfx, Pass, Attorney) ->
    case ana_pkcs12:read(Pfx, Pass) of
        {error, Why} -> {error, Why};
        {ok, #{cert := Cert, chain := Chain}} ->
            Info = ana_pkcs12:cert_info(Cert),
            Now = calendar:universal_time(),
            if
                map_get(not_after, Info) =< Now -> {error, expired};
                map_get(not_before, Info) > Now -> {error, not_yet_valid};
                true ->
                    case holder(Info, Attorney) of
                        {ok, Doc, Kind} -> {ok, Info#{document => Doc, document_kind => Kind}, length(Chain)};
                        E -> E
                    end
            end
    end.

%% The holder: an e-CNPJ of one of the companies, or an e-CPF of the attorney informed.
holder(#{cnpj := Cnpj}, _) when is_binary(Cnpj) ->
    {ok, Rows} = ana_db:rows("SELECT regexp_replace(tax_id, '\\D', '', 'g') AS d FROM base.company", []),
    case lists:member(Cnpj, [D || #{<<"d">> := D} <- Rows]) of
        true -> {ok, Cnpj, <<"cnpj">>};
        false -> {error, {other_holder, Cnpj}}
    end;
holder(#{cpf := Cpf}, Attorney) when is_binary(Cpf) ->
    case digits(Attorney) of
        Cpf -> {ok, Cpf, <<"cpf">>};
        _ -> {error, {attorney, Cpf}}
    end;
holder(_, _) -> {error, not_icp}.

digits(B) when is_binary(B) -> << <<C>> || <<C>> <= B, C >= $0, C =< $9 >>;
digits(_) -> <<>>.

store(Pfx, Pass, Info, ChainSize, Obligations, Who) ->
    Sha = maps:get(sha256, Info),
    case ana_db:one("SELECT id FROM gov.certificate WHERE sha256 = $1", [Sha]) of
        {ok, #{<<"id">> := _}} -> {error, <<"este certificado já foi carregado"/utf8>>};
        _ ->
            {ok, #{<<"id">> := Id}} = ana_db:one("SELECT nextval('gov.certificate_id_seq')::int AS id", []),
            IdB = integer_to_binary(Id),
            {FC, FN, FT} = ana_vault:encrypt(<<"gov-cert">>, <<IdB/binary, ":file">>, Pfx),
            {PC, PN, PT} = ana_vault:encrypt(<<"gov-cert">>, <<IdB/binary, ":password">>, Pass),
            {ok, _} = ana_db:exec(
                "INSERT INTO gov.certificate (id, holder, document, document_kind, issuer, serial, not_before, not_after, "
                "  sha256, chain_size, obligations, file_cipher, file_nonce, file_tag, pass_cipher, pass_nonce, pass_tag, "
                "  loaded_by) VALUES ($1, $2, $3, $4, $5, $6, $7::text::timestamptz, $8::text::timestamptz, $9, $10, "
                "  $11::text[], $12, $13, $14, $15, $16, $17, $18)",
                [Id, maps:get(subject, Info), maps:get(document, Info), maps:get(document_kind, Info),
                 maps:get(issuer, Info), maps:get(serial, Info), iso(maps:get(not_before, Info)),
                 iso(maps:get(not_after, Info)), Sha, ChainSize, Obligations, FC, FN, FT, PC, PN, PT, Who]),
            use(Id, <<"load">>, Who, #{document => maps:get(document, Info), not_after => iso(maps:get(not_after, Info))}),
            ok = ana_admin:log(Who, <<"gov.certificate.load">>, IdB, null,
                               #{holder => maps:get(subject, Info), document => maps:get(document, Info)}),
            test_certificate(Id, #{username => Who})
    end.

iso({{Y, Mo, D}, {H, Mi, S}}) ->
    iolist_to_binary(io_lib:format("~4..0b-~2..0b-~2..0bT~2..0b:~2..0b:~2..0bZ", [Y, Mo, D, H, Mi, S])).

%% A status consultation on each active service the certificate covers; all answered → active.
test_certificate(Id, #{username := Who}) ->
    case ana_db:one("SELECT id, document, obligations, status FROM gov.certificate WHERE id = $1", [Id]) of
        {ok, #{<<"status">> := St}} when St =/= <<"testing">> ->
            {error, <<"só um certificado em teste é testado"/utf8>>};
        {ok, #{<<"document">> := Doc, <<"obligations">> := Obs}} ->
            {ok, Svcs} = ana_db:rows("SELECT code FROM gov.service WHERE active AND (cardinality($1::text[]) = 0 "
                                     "OR obligation = ANY($1::text[])) ORDER BY code", [Obs]),
            Results = [{C, ana_gov_worker:status(C, Id)} || #{<<"code">> := C} <- Svcs],
            Failed = [{C, why(R)} || {C, R} <- Results, not passed(R)],
            Report = [#{service => C, ok => passed(R), message => why(R)} || {C, R} <- Results],
            use(Id, <<"test">>, Who, #{services => Report}),
            case Failed of
                [] ->
                    {ok, Old} = ana_db:transaction(fun(C) ->
                        {ok, O} = ana_db:rows(C, "UPDATE gov.certificate SET status = 'replaced', replaced_at = now() "
                                                 "WHERE document = $1 AND status = 'active' AND id <> $2 RETURNING id", [Doc, Id]),
                        {ok, _} = ana_db:rows(C, "UPDATE gov.certificate SET status = 'active', activated_at = now(), "
                                                 "tested_at = now(), status_reason = $2 WHERE id = $1",
                                              [Id, case Svcs of [] -> <<"sem serviço para testar"/utf8>>; _ -> null end]),
                        {ok, O}
                    end),
                    _ = [begin
                             use(O, <<"replace">>, Who, #{by => Id}),
                             ana_gov_cert:drop(O)
                         end || #{<<"id">> := O} <- Old],
                    %% T-072-02: the expiry warnings of the replaced certificates close by themselves.
                    _ = [ana_db:exec("UPDATE bpm.task SET status = 'done', how = 'auto', done_by = $2, outcome = 'done', "
                                     "comment = 'certificado novo ativo', finished_at = now() "
                                     "WHERE context->>'certificate' = $1 AND status IN ('ready', 'waiting')",
                                     [integer_to_binary(O), Who]) || #{<<"id">> := O} <- Old],
                    use(Id, <<"activate">>, Who, #{}),
                    ok = ana_admin:log(Who, <<"gov.certificate.activate">>, integer_to_binary(Id), null, null),
                    {ok, #{id => Id, status => <<"active">>, tests => Report,
                           replaced => [O || #{<<"id">> := O} <- Old]}};
                [{Svc, Why} | _] ->
                    Reason = <<"o serviço "/utf8, Svc/binary, " não respondeu com este certificado: "/utf8, Why/binary>>,
                    {ok, _} = ana_db:exec("UPDATE gov.certificate SET tested_at = now(), status_reason = $2 WHERE id = $1",
                                          [Id, Reason]),
                    {ok, #{id => Id, status => <<"testing">>, reason => Reason, tests => Report}}
            end;
        _ -> {error, not_found}
    end.

passed({ok, #{state := up}}) -> true;
passed(_) -> false.

why({ok, #{state := up, ms := Ms}}) -> <<"respondeu em "/utf8, (integer_to_binary(Ms))/binary, " ms">>;
why({ok, #{code := C, message := M}}) -> <<C/binary, " — "/utf8, M/binary>>;
why({error, M}) when is_binary(M) -> M;
why(Other) -> unicode:characters_to_binary(io_lib:format("~0p", [Other])).

revoke_certificate(Id, B, #{username := Who}) ->
    Reason = case maps:get(<<"reason">>, B, null) of R when is_binary(R), R =/= <<>> -> R; _ -> null end,
    case Reason of
        null -> {error, <<"diga o motivo da revogação"/utf8>>};
        _ ->
            case ana_db:exec("UPDATE gov.certificate SET status = 'revoked', status_reason = $2 "
                             "WHERE id = $1 AND status <> 'revoked'", [Id, Reason]) of
                {ok, 1} ->
                    ana_gov_cert:drop(Id),
                    use(Id, <<"revoke">>, Who, #{reason => Reason}),
                    ok = ana_admin:log(Who, <<"gov.certificate.revoke">>, integer_to_binary(Id), null, #{reason => Reason}),
                    {ok, #{id => Id, status => <<"revoked">>}};
                _ -> {error, not_found}
            end
    end.

use(Id, Kind, Who, Detail) ->
    _ = ana_db:exec("INSERT INTO gov.certificate_use (certificate_id, kind, username, detail) VALUES ($1, $2, $3, $4::text::jsonb)",
                    [Id, Kind, Who, iolist_to_binary(json:encode(Detail))]),
    ok.

%% CA-072-02: a refused file is not stored; only the refusal (with the hash, to recognize the same file again).
refused(Who, Why, Pfx) ->
    _ = ana_db:exec("INSERT INTO gov.certificate_use (certificate_id, kind, username, detail) "
                    "VALUES (NULL, 'load_refused', $1, $2::text::jsonb)",
                    [Who, iolist_to_binary(json:encode(#{reason => error_text(Why),
                                                         sha256 => binary:encode_hex(crypto:hash(sha256, Pfx), lowercase)}))]),
    ok = ana_admin:log(Who, <<"gov.certificate.load_refused">>, <<"certificate">>, null, #{reason => error_text(Why)}),
    ok.

-spec error_text(term()) -> binary().
error_text(wrong_password) -> <<"senha incorreta"/utf8>>;
error_text(corrupt) -> <<"arquivo inválido ou corrompido: esperado um certificado A1 (.pfx ou .p12)"/utf8>>;
error_text(no_key) -> <<"o arquivo não tem a chave privada"/utf8>>;
error_text(no_certificate) -> <<"o arquivo não tem o certificado"/utf8>>;
error_text(key_mismatch) -> <<"a chave do arquivo não corresponde ao certificado"/utf8>>;
error_text(expired) -> <<"certificado vencido"/utf8>>;
error_text(not_yet_valid) -> <<"certificado ainda não está valendo"/utf8>>;
error_text(not_icp) -> <<"não é um certificado ICP-Brasil de empresa (e-CNPJ) nem de pessoa (e-CPF)"/utf8>>;
error_text({other_holder, Cnpj}) -> <<"o CNPJ do certificado ("/utf8, Cnpj/binary, ") não é de uma empresa cadastrada"/utf8>>;
error_text({attorney, _}) -> <<"certificado de pessoa (e-CPF): informe o CPF do procurador, igual ao do certificado"/utf8>>;
error_text({unsupported, What}) ->
    <<"formato não suportado: "/utf8, (unicode:characters_to_binary(io_lib:format("~0p", [What])))/binary>>;
error_text(W) -> unicode:characters_to_binary(io_lib:format("~0p", [W])).

%% ------------------------------------------------------------------ services

services() ->
    ana_db:rows("SELECT s.code, s.description, s.obligation, s.authority, s.state, s.environment, s.profile, s.sign_alg, "
                "  s.sign_placement, s.status_url, s.submit_url, s.consult_url, s.trust_roots IS NOT NULL AS own_roots, "
                "  s.rate_per_min, s.timeout_ms, s.retention_years, s.options, s.active, s.updated_at, s.updated_by, "
                "  st.state AS health, st.since AS health_since, st.detail AS health_detail, "
                "  (SELECT count(*) FROM gov.transmission t WHERE t.service = s.code AND t.status IN "
                "     ('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable')) AS in_queue "
                "FROM gov.service s LEFT JOIN gov.service_state st ON st.service = s.code ORDER BY s.obligation, s.code", []).

save_service(Code, B, #{username := Who}) ->
    F = fun(K, D) -> case maps:get(K, B, D) of null -> D; V -> V end end,
    Params = [Code, F(<<"description">>, <<>>), F(<<"obligation">>, null), F(<<"authority">>, <<>>), F(<<"state">>, null),
              F(<<"environment">>, null), F(<<"profile">>, <<"nfe_soap">>), F(<<"sign_alg">>, <<"sha1">>),
              F(<<"sign_placement">>, <<"sibling">>), F(<<"status_url">>, null), F(<<"submit_url">>, null),
              F(<<"consult_url">>, null), F(<<"trust_roots">>, null), F(<<"rate_per_min">>, 120),
              F(<<"timeout_ms">>, 30000), F(<<"retention_years">>, 5), F(<<"active">>, true), Who,
              case maps:get(<<"options">>, B, null) of #{} = O -> iolist_to_binary(json:encode(O)); _ -> null end],
    case ana_db:exec(
        "INSERT INTO gov.service (code, description, obligation, authority, state, environment, profile, sign_alg, "
        "  sign_placement, status_url, submit_url, consult_url, trust_roots, rate_per_min, timeout_ms, retention_years, "
        "  active, updated_by, options) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, "
        "  $17, $18, COALESCE($19::text::jsonb, '{}')) "
        "ON CONFLICT (code) DO UPDATE SET description = EXCLUDED.description, obligation = EXCLUDED.obligation, "
        "  authority = EXCLUDED.authority, state = EXCLUDED.state, environment = EXCLUDED.environment, "
        "  profile = EXCLUDED.profile, sign_alg = EXCLUDED.sign_alg, sign_placement = EXCLUDED.sign_placement, "
        "  status_url = EXCLUDED.status_url, submit_url = EXCLUDED.submit_url, consult_url = EXCLUDED.consult_url, "
        "  trust_roots = EXCLUDED.trust_roots, rate_per_min = EXCLUDED.rate_per_min, timeout_ms = EXCLUDED.timeout_ms, "
        "  retention_years = EXCLUDED.retention_years, active = EXCLUDED.active, "
        "  options = COALESCE($19::text::jsonb, gov.service.options), updated_at = now(), "
        "  updated_by = EXCLUDED.updated_by", Params) of
        {ok, _} ->
            ok = ana_admin:log(Who, <<"gov.service.save">>, Code, null, maps:without([<<"trust_roots">>], B)),
            {ok, #{code => Code}};
        {error, #{message := M}} -> {error, <<"serviço inválido: "/utf8, M/binary>>};
        {error, _} -> {error, <<"serviço inválido"/utf8>>}
    end.

%% ------------------------------------------------------------------ transmissions

transmissions(Q) ->
    ana_db:rows("SELECT id, obligation, service, doc_key, status, attempts, next_at, certificate_id, signed_at, sent_at, "
                "  receipt, protocol, code, message, signed_file, response_file, sha256, created_by, created_at, done_at "
                "FROM gov.transmission WHERE ($1::text IS NULL OR status = $1) AND ($2::text IS NULL OR service = $2) "
                "  AND ($3::text IS NULL OR doc_key = $3) ORDER BY id DESC LIMIT 200",
                [maps:get(<<"status">>, Q, null), maps:get(<<"service">>, Q, null), maps:get(<<"doc_key">>, Q, null)]).
