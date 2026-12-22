%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% The worker of one government service (spec 072, T-072-06; like the connectors of spec 062: a slow service never
%% holds the others back). It claims the due transmissions of its service with a lease and walks each one:
%%
%%   queued        → sign with the active certificate of the obligation, archive the signed document (RNF-072-02)
%%   signed        → mark sent (written before the bytes leave), send
%%   unavailable   → the service did not take it (connection refused, 108/109): send again
%%   sent (stale)  → a node died while sending: consult first
%%   unknown       → sent without an answer: consult by the key; send again only if the service does not know it
%%   processing    → consult until there is a protocol
%%
%% The standardized result (D1) closes the row (authorized | rejected), archives the answer and calls the obligation's
%% program (on_result) after that commit.
-module(ana_gov_worker).
-behaviour(gen_server).
-export([start_link/1, poke/1, status/2, backoff_s/1, process/2]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2]).

-define(MAX_RUNNING, 4).
-define(IDLE_MS, 300000).
-define(LEASE, "5 minutes").
-define(SYSTEM, #{username => <<"system">>, role => <<"developer">>}).
-define(LIVE, "('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable')").

start_link(Service) -> gen_server:start_link(?MODULE, Service, []).

poke(Pid) -> gen_server:cast(Pid, poke).

init(Service) ->
    {ok, #{service => Service, running => 0, window => {0, 0}}, ?IDLE_MS}.

handle_call(_, _, S) -> {reply, ok, S, ?IDLE_MS}.

handle_cast(poke, S) -> {noreply, claim(S), ?IDLE_MS};
handle_cast(_, S) -> {noreply, S, ?IDLE_MS}.

handle_info({done, More}, S = #{running := N}) ->
    S1 = S#{running := max(0, N - 1)},
    {noreply, case More of true -> claim(S1); false -> S1 end, ?IDLE_MS};
handle_info(timeout, S = #{running := 0}) -> {stop, normal, S};
handle_info(_, S) -> {noreply, S, ?IDLE_MS}.

claim(S = #{running := Running}) when Running >= ?MAX_RUNNING -> S;
claim(S = #{service := Code, running := Running, window := Window}) ->
    case ana_ha:refusing() orelse service(Code) of
        true -> S;
        undefined -> S;
        Svc ->
            %% The rate of the service, per minute and node.
            Minute = erlang:system_time(second) div 60,
            Used = case Window of {Minute, U} -> U; _ -> 0 end,
            Free = min(?MAX_RUNNING - Running, maps:get(<<"rate_per_min">>, Svc) - Used),
            case Free > 0 of
                false -> S;
                true ->
                    Rows = claim_rows(Code, Free),
                    Self = self(),
                    _ = [spawn(fun() ->
                                       try process(Svc, T)
                                       catch C:R:St ->
                                               logger:error("gov ~ts transmission ~p: ~0p:~0p ~0p",
                                                            [Code, maps:get(<<"id">>, T), C, R, St]),
                                               crashed(T)
                                       after Self ! {done, length(Rows) =:= Free}
                                       end
                               end) || T <- Rows],
                    S#{running := Running + length(Rows), window := {Minute, Used + length(Rows)}}
            end
    end.

service(Code) ->
    case ana_db:one("SELECT code, obligation, environment, profile, sign_alg, sign_placement, status_url, submit_url, "
                    "  consult_url, trust_roots, rate_per_min, timeout_ms, retention_years, options, state, active "
                    "FROM gov.service WHERE code = $1", [Code]) of
        {ok, #{<<"active">> := true} = Svc} -> Svc;
        _ -> undefined
    end.

claim_rows(Code, N) ->
    case ana_db:rows(
        "WITH c AS (SELECT t.id FROM gov.transmission t "
        "  WHERE t.service = $2 AND t.next_at <= now() AND t.status IN " ?LIVE
        "    AND (t.lease_until IS NULL OR t.lease_until < now()) "
        "    AND (t.ordering_key IS NULL OR NOT EXISTS (SELECT 1 FROM gov.transmission p WHERE p.service = t.service "
        "         AND p.ordering_key = t.ordering_key AND p.id < t.id AND p.status IN " ?LIVE ")) "
        "  ORDER BY t.next_at, t.id LIMIT $1 FOR UPDATE SKIP LOCKED) "
        "UPDATE gov.transmission t SET attempts = t.attempts + 1, lease_until = now() + interval '" ?LEASE "', node = $3 "
        "FROM c WHERE t.id = c.id "
        "RETURNING t.id, t.obligation, t.service, t.doc_key, t.ref_id, t.status, t.document, t.attempts, t.certificate_id, "
        "  t.signed_file, t.on_result, t.created_by, t.receipt", [N, Code, atom_to_binary(node())]) of
        {ok, Rows} -> Rows;
        _ -> []
    end.

%% ------------------------------------------------------------------ the walk of one transmission

process(Svc, T = #{<<"status">> := Status}) ->
    case Status of
        <<"queued">> ->
            case sign(Svc, T) of
                {ok, Signed, Cert} -> send(Svc, T#{<<"certificate_id">> := Cert}, Signed);
                {failed, Code, Msg} -> finish(Svc, T, <<"failed">>, Code, Msg, null, null)
            end;
        S when S =:= <<"signed">>; S =:= <<"unavailable">> ->
            case signed_document(T) of
                {ok, Signed} -> send(Svc, T, Signed);
                {error, Msg} -> finish(Svc, T, <<"failed">>, <<"ARCHIVE">>, Msg, null, null)
            end;
        _ -> consult(Svc, T)                                    % sent (a node died), unknown, processing
    end.

sign(Svc = #{<<"obligation">> := Ob}, T = #{<<"document">> := Doc}) ->
    case active_certificate(Ob) of
        undefined ->
            {failed, <<"CERTIFICATE">>, <<"nenhum certificado ativo para a obrigação "/utf8, Ob/binary>>};
        Cert ->
            Ref = case maps:get(<<"ref_id">>, T) of null -> <<>>; R -> R end,
            Opts = #{alg => case maps:get(<<"sign_alg">>, Svc) of <<"sha256">> -> sha256; _ -> sha end,
                     placement => binary_to_atom(maps:get(<<"sign_placement">>, Svc))},
            case ana_gov_cert:sign(Cert, Doc, Ref, Opts) of
                {ok, Signed} ->
                    case archive(Svc, T, <<"signed">>, Signed) of
                        {ok, File, Sha} ->
                            {ok, _} = ana_db:exec(
                                "UPDATE gov.transmission SET status = 'signed', certificate_id = $2, signed_at = now(), "
                                "signed_file = $3, sha256 = $4, document = NULL WHERE id = $1",
                                [maps:get(<<"id">>, T), Cert, File, Sha]),
                            {ok, Signed, Cert};
                        {error, Msg} -> {failed, <<"ARCHIVE">>, Msg}
                    end;
                {error, {reference_not_found, _}} ->
                    {failed, <<"DOCUMENT">>, <<"o elemento a assinar (Id) não está no documento"/utf8>>};
                {error, Why} when is_binary(Why) -> {failed, <<"DOCUMENT">>, Why};
                {error, Why} -> {failed, <<"CERTIFICATE">>, describe(Why)}
            end
    end.

%% The certificate that signs for an obligation: the active one that covers it, the one valid longest.
active_certificate(Ob) ->
    case ana_db:one("SELECT id FROM gov.certificate WHERE status = 'active' AND not_after > now() "
                    "AND (obligations = '{}' OR $1 = ANY(obligations)) ORDER BY not_after DESC LIMIT 1", [Ob]) of
        {ok, #{<<"id">> := Id}} -> Id;
        _ -> undefined
    end.

%% The module of the service's message profile (spec 059, etapa 2): the same walk for every layout.
profile(#{<<"profile">> := <<"nfse_rest">>}) -> ana_gov_nfse;
profile(_) -> ana_gov_nfe.

send(Svc, T = #{<<"id">> := Id}, Signed) ->
    Mod = profile(Svc),
    {Method, Url, Headers, Body} = Mod:http(submit, Svc, Signed),
    case tls(Svc, maps:get(<<"certificate_id">>, T), Url) of
        {error, Why} -> release(T, <<"signed">>, describe(Why));
        {ok, Ssl} ->
            %% The intent is written before the bytes leave: a node that dies now leaves "sent", consulted later.
            {ok, _} = ana_db:exec("UPDATE gov.transmission SET status = 'sent', sent_at = now() WHERE id = $1", [Id]),
            T0 = erlang:monotonic_time(millisecond),
            case ana_gov_http:request(Method, Url, Headers, Body, Ssl, maps:get(<<"timeout_ms">>, Svc)) of
                {error, not_sent, Why} ->
                    ana_gov:report(maps:get(<<"code">>, Svc), down, describe(Why)),
                    release(T, <<"unavailable">>, <<"serviço não recebeu: "/utf8, (describe(Why))/binary>>);
                {error, sent, Why} ->
                    ana_gov:report(maps:get(<<"code">>, Svc), down, describe(Why)),
                    retry(T, <<"unknown">>, 30, <<"enviado sem resposta ("/utf8, (describe(Why))/binary,
                                                   "): será consultado antes de qualquer reenvio"/utf8>>);
                {ok, Http, Resp} ->
                    case Mod:answer(submit, Svc, Http, Resp) of
                        {http, _} ->
                            ana_gov:report(maps:get(<<"code">>, Svc), down, <<"HTTP ", (integer_to_binary(Http))/binary>>),
                            retry(T, <<"unknown">>, 30, <<"serviço respondeu HTTP "/utf8, (integer_to_binary(Http))/binary,
                                                           ": será consultado antes de qualquer reenvio"/utf8>>);
                        {Result, Archived} ->
                            ana_gov:report(maps:get(<<"code">>, Svc), up, erlang:monotonic_time(millisecond) - T0),
                            submitted(Svc, T, Result, Archived)
                    end
            end
    end.

submitted(Svc, T, Result, Resp) ->
    case Result of
        {authorized, C, M, Prot} -> finish(Svc, T, <<"authorized">>, C, M, Prot, Resp);
        {rejected, C, M} -> finish(Svc, T, <<"rejected">>, C, M, null, Resp);
        {processing, C, M, Rec} ->
            {ok, _} = ana_db:exec("UPDATE gov.transmission SET receipt = $2 WHERE id = $1", [maps:get(<<"id">>, T), Rec]),
            retry(T, <<"processing">>, 30, <<C/binary, " — "/utf8, M/binary>>);
        {duplicate, C, M} -> retry(T, <<"unknown">>, 0, <<C/binary, " — "/utf8, M/binary, " (consultando)">>);
        {unavailable, C, M} ->
            ana_gov:report(maps:get(<<"code">>, Svc), down, M),
            release(T, <<"unavailable">>, <<C/binary, " — "/utf8, M/binary>>)
    end.

consult(Svc, T = #{<<"doc_key">> := Key}) ->
    Cert = case maps:get(<<"certificate_id">>, T) of
               null -> active_certificate(maps:get(<<"obligation">>, Svc));
               Signer -> Signer
           end,
    case Cert of
        undefined -> release(T, <<"unknown">>, <<"nenhum certificado para consultar"/utf8>>);
        _ -> consult(Svc, T, Cert, consult, Key, 2)
    end.

%% One consultation; a profile may need a second read (the NFS-e: the DPS tells the key, the key gives the note).
consult(_Svc, T, _Cert, _Kind, _Arg, 0) -> release(T, keep(T), <<"consulta sem conclusão"/utf8>>);
consult(Svc, T, Cert, Kind, Arg, Steps) ->
    Mod = profile(Svc),
    {Method, Url, Headers, Body} = Mod:http(Kind, Svc, Arg),
    case tls(Svc, Cert, Url) of
        {error, Why} -> release(T, keep(T), describe(Why));
        {ok, Ssl} ->
            case ana_gov_http:request(Method, Url, Headers, Body, Ssl, maps:get(<<"timeout_ms">>, Svc)) of
                {ok, Http, Resp} ->
                    case Mod:answer(Kind, Svc, Http, Resp) of
                        {http, _} -> release(T, keep(T), <<"consulta: HTTP "/utf8, (integer_to_binary(Http))/binary>>);
                        {follow, Next, NextArg} -> consult(Svc, T, Cert, Next, NextArg, Steps - 1);
                        {Result, Archived} ->
                            ana_gov:report(maps:get(<<"code">>, Svc), up, 0),
                            consulted(Svc, T, Cert, Result, Archived)
                    end;
                {error, _, Why} ->
                    ana_gov:report(maps:get(<<"code">>, Svc), down, describe(Why)),
                    release(T, keep(T), <<"consulta: "/utf8, (describe(Why))/binary>>)
            end
    end.

consulted(Svc, T, Cert, Result, Archived) ->
    case consult_result(Result) of
        {authorized, C, M, Prot} -> finish(Svc, T, <<"authorized">>, C, M, Prot, Archived);
        {rejected, C, M} -> finish(Svc, T, <<"rejected">>, C, M, null, Archived);
        {processing, C, M, _} -> retry(T, <<"processing">>, 30, <<C/binary, " — "/utf8, M/binary>>);
        {not_found, _, _} ->
            %% The service does not know the document: only now it is sent again (CA-072-01).
            case signed_document(T) of
                {ok, Signed} -> send(Svc, T#{<<"certificate_id">> := Cert}, Signed);
                {error, Msg} -> finish(Svc, T, <<"failed">>, <<"ARCHIVE">>, Msg, null, null)
            end;
        {unavailable, C, M} -> release(T, keep(T), <<C/binary, " — "/utf8, M/binary>>)
    end.

%% A "duplicate" in a consultation is no answer about the document (NF-e: the protocol of another receipt).
consult_result({duplicate, C, M}) -> {unavailable, C, M};
consult_result(R) -> R.

%% A consultation that did not answer keeps what is known: a "sent" without an answer is "unknown".
keep(#{<<"status">> := <<"processing">>}) -> <<"processing">>;
keep(_) -> <<"unknown">>.

tls(#{<<"trust_roots">> := Roots}, Cert, Url) ->
    #{host := Host} = uri_string:parse(Url),
    ana_gov_cert:tls_opts(Cert, Host, Roots).

%% The signed document, from the archive (it is kept there and nowhere else).
signed_document(#{<<"signed_file">> := File}) when is_integer(File) ->
    case ana_files:get_binary(?SYSTEM, File, null) of
        {ok, #{data := Gz}} -> {ok, zlib:gunzip(Gz)};
        _ -> {error, <<"documento assinado indisponível na guarda"/utf8>>}
    end;
signed_document(_) -> {error, <<"documento assinado não encontrado"/utf8>>}.

%% ------------------------------------------------------------------ endings

%% Back to the queue with the backoff of the attempt (30 s, 2, 10, 30 min).
release(T = #{<<"attempts">> := A}, Status, Msg) -> retry(T, Status, backoff_s(A), Msg).

retry(#{<<"id">> := Id}, Status, Seconds, Msg) ->
    {ok, _} = ana_db:exec("UPDATE gov.transmission SET status = $2, message = $3, lease_until = NULL, "
                          "next_at = now() + make_interval(secs => $4) WHERE id = $1",
                          [Id, Status, trunc_msg(Msg), Seconds]),
    ana_gov:wake_at(Seconds),
    ok.

%% An internal error mid-walk: what was being sent is treated as sent without an answer (consulted first).
crashed(#{<<"id">> := Id, <<"attempts">> := A}) ->
    _ = ana_db:exec("UPDATE gov.transmission SET status = CASE WHEN status = 'sent' THEN 'unknown' ELSE status END, "
                    "message = 'erro interno; nova tentativa', lease_until = NULL, "
                    "next_at = now() + make_interval(secs => $2) WHERE id = $1", [Id, backoff_s(A)]),
    ok.

-spec backoff_s(pos_integer()) -> pos_integer().
backoff_s(1) -> 30;
backoff_s(2) -> 120;
backoff_s(3) -> 600;
backoff_s(_) -> 1800.

finish(Svc, T = #{<<"id">> := Id}, Status, Code, Msg, Protocol, Resp) ->
    RespFile = case Resp of
                   null -> null;
                   _ -> case archive(Svc, T, <<"response">>, Resp) of
                            {ok, F, _} -> F;
                            _ -> null
                        end
               end,
    {ok, _} = ana_db:exec("UPDATE gov.transmission SET status = $2, code = $3, message = $4, protocol = $5, "
                          "response_file = $6, lease_until = NULL, done_at = now(), document = CASE WHEN $2 = 'failed' "
                          "THEN document ELSE NULL END WHERE id = $1",
                          [Id, Status, Code, trunc_msg(Msg), Protocol, RespFile]),
    on_result(T, Status, Code, Msg, Protocol),
    ok.

%% The obligation's program learns the result after its commit, as the user who sent the document.
on_result(#{<<"on_result">> := null}, _, _, _, _) -> ok;
on_result(T = #{<<"on_result">> := Program, <<"created_by">> := Who}, Status, Code, Msg, Protocol) ->
    case ana_db:one("SELECT username, role FROM ana_system.app_user WHERE username = $1 AND active", [Who]) of
        {ok, #{<<"username">> := U, <<"role">> := R}} ->
            Params = #{<<"transmission">> => maps:get(<<"id">>, T), <<"doc_key">> => maps:get(<<"doc_key">>, T),
                       <<"obligation">> => maps:get(<<"obligation">>, T), <<"status">> => Status, <<"code">> => Code,
                       <<"message">> => Msg, <<"protocol">> => Protocol},
            _ = ana_execution:run(Program, Params, #{username => U, role => R}, #{origin => <<"internal">>}),
            ok;
        _ -> logger:warning("gov: on_result ~ts not run: user ~ts inactive", [Program, Who])
    end.

%% T-072-10: compressed, once, in "Governo/<obrigação>/<ano>", with sha256 and the retention of the service.
archive(Svc, #{<<"id">> := Id, <<"obligation">> := Ob, <<"doc_key">> := Key}, Kind, Bin) ->
    {{Year, _, _}, _} = calendar:universal_time(),
    Folder = ana_files:gov_folder(Ob, Year),
    Name = <<(safe(Key))/binary, (case Kind of <<"signed">> -> <<"-assinado">>; _ -> <<"-retorno">> end)/binary,
             "-", (integer_to_binary(Id))/binary, ".xml.gz">>,
    Sha = binary:encode_hex(crypto:hash(sha256, Bin), lowercase),
    case ana_files:put_binary(?SYSTEM, Folder, Name, zlib:gzip(Bin), <<"guarda legal (spec 072)">>, null) of
        {ok, #{file := File}} ->
            {ok, _} = ana_db:exec(
                "INSERT INTO gov.archive (transmission_id, kind, file_id, sha256, size, retain_until) "
                "VALUES ($1, $2, $3, $4, $5, current_date + make_interval(years => $6)) "
                "ON CONFLICT (transmission_id, kind) DO NOTHING",
                [Id, Kind, File, Sha, byte_size(Bin), maps:get(<<"retention_years">>, Svc)]),
            {ok, File, Sha};
        {error, Why} when is_binary(Why) -> {error, <<"guarda: "/utf8, Why/binary>>};
        _ -> {error, <<"guarda indisponível"/utf8>>}
    end.

safe(Key) -> re:replace(Key, "[^A-Za-z0-9_.-]", "_", [global, {return, binary}]).

trunc_msg(M) when byte_size(M) > 2000 -> binary:part(M, 0, 2000);
trunc_msg(M) -> M.

describe(B) when is_binary(B) -> B;
describe(revoked) -> <<"certificado revogado"/utf8>>;
describe(vault_off) -> <<"cofre desligado: defina ANA_MASTER_KEY"/utf8>>;
describe(vault_mismatch) -> <<"certificado não abre com a chave mestra atual"/utf8>>;
describe(wrong_password) -> <<"senha do certificado não confere"/utf8>>;
describe({connect, {tls_alert, {_, D}}}) -> <<"TLS: ", (unicode:characters_to_binary(D))/binary>>;
describe({connect, W}) -> <<"conexão: "/utf8, (unicode:characters_to_binary(io_lib:format("~0p", [W])))/binary>>;
describe(W) -> unicode:characters_to_binary(io_lib:format("~0p", [W])).

%% ------------------------------------------------------------------ status of the service

%% A status consultation now, with the certificate given (or the active one of the obligation).
-spec status(binary(), integer() | undefined) -> {ok, map()} | {error, binary()}.
status(Code, CertId) ->
    case ana_db:one("SELECT code, obligation, environment, profile, status_url, submit_url, consult_url, trust_roots, "
                    "  timeout_ms, options, state FROM gov.service WHERE code = $1", [Code]) of
        {ok, #{} = Svc} ->
            Cert = case CertId of
                       undefined -> active_certificate(maps:get(<<"obligation">>, Svc));
                       _ -> CertId
                   end,
            Mod = profile(Svc),
            {Method, Url, Headers, Body} = Mod:http(status, Svc, <<>>),
            case Cert =/= undefined andalso tls(Svc, Cert, Url) of
                false -> {error, <<"nenhum certificado ativo para a obrigação"/utf8>>};
                {error, Why} -> {error, describe(Why)};
                {ok, Ssl} ->
                    T0 = erlang:monotonic_time(millisecond),
                    case ana_gov_http:request(Method, Url, Headers, Body, Ssl, maps:get(<<"timeout_ms">>, Svc)) of
                        {ok, Http, Resp} ->
                            Ms = erlang:monotonic_time(millisecond) - T0,
                            case Mod:answer(status, Svc, Http, Resp) of
                                {http, _} ->
                                    ana_gov:report(Code, down, <<"HTTP ", (integer_to_binary(Http))/binary>>),
                                    {ok, #{service => Code, state => down, code => integer_to_binary(Http),
                                           message => <<"serviço respondeu HTTP "/utf8, (integer_to_binary(Http))/binary>>}};
                                {State, C, M} ->
                                    ana_gov:report(Code, State, case State of up -> Ms; down -> M end),
                                    {ok, #{service => Code, state => State, code => C, message => M, ms => Ms}}
                            end;
                        {error, _, Why} ->
                            ana_gov:report(Code, down, describe(Why)),
                            {ok, #{service => Code, state => down, code => <<"-">>, message => describe(Why)}}
                    end
            end;
        _ -> {error, <<"serviço não encontrado"/utf8>>}
    end.
