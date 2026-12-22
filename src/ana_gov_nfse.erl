%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Message profile "nfse_rest" (spec 059, fase 1, etapa 2): the API of the national NFS-e (Sefin Nacional), JSON over
%% HTTPS with the client certificate, as the contributors' manual of the Emissor Público Nacional describes it:
%%   POST /nfse            the signed DPS, compressed and in base64; the NFS-e is generated synchronously (or refused);
%%   GET  /dps/{id}        the access key of the NFS-e generated from a DPS — the consultation before any resend;
%%   GET  /nfse/{chave}    the NFS-e itself (kept in the legal archive);
%%   GET  .../convenio     the municipal parameters: the status consultation of the service.
%% The JSON field names are data (gov.service.options.fields, P21), and so are the rejection codes that mean "this DPS
%% is already an NFS-e" (options.duplicate_codes), with the defaults below: the restricted production's
%% documentation could not be read automatically (spec 059, plan) — the homologation (fase 1h) confirms them and a
%% difference is fixed by data, not by code. The DPS id is the transmission's doc_key; the access key is the protocol.
-module(ana_gov_nfse).
-export([http/3, answer/4, field/2]).

-define(DEFAULT_FIELDS, #{<<"dps">> => <<"dpsXmlGZipB64">>, <<"key">> => <<"chaveAcesso">>,
                          <<"nfse">> => <<"nfseXmlGZipB64">>, <<"errors">> => <<"erros">>, <<"code">> => <<"Codigo">>,
                          <<"text">> => <<"Descricao">>, <<"detail">> => <<"Complemento">>}).

%% Kind: status | submit | consult (by the DPS id) | fetch (the NFS-e, by its access key).
-spec http(status | submit | consult | fetch, map(), binary()) -> {binary(), binary(), [{binary(), binary()}], binary()}.
http(status, Svc, _) ->
    {<<"GET">>, maps:get(<<"status_url">>, Svc), accept(), <<>>};
http(submit, Svc, Signed) ->
    Body = iolist_to_binary(json:encode(#{field(Svc, <<"dps">>) => base64:encode(zlib:gzip(Signed))})),
    {<<"POST">>, maps:get(<<"submit_url">>, Svc), [{<<"Content-Type">>, <<"application/json">>} | accept()], Body};
http(consult, Svc, DpsId) ->
    {<<"GET">>, join(maps:get(<<"consult_url">>, Svc), DpsId), accept(), <<>>};
http(fetch, Svc, Key) ->
    Base = case options(Svc) of
               #{<<"nfse_url">> := U} when is_binary(U) -> U;
               _ -> maps:get(<<"submit_url">>, Svc)
           end,
    {<<"GET">>, join(Base, Key), accept(), <<>>}.

accept() -> [{<<"Accept">>, <<"application/json">>}].

join(Base, Part) ->
    B = string:trim(Base, trailing, "/"),
    Safe = uri_string:quote(Part),
    <<B/binary, "/", Safe/binary>>.

%% The answer by the HTTP status. {Result, What to archive} for the document; {follow, fetch, Key} when the DPS is known
%% and the NFS-e is read next; {up | down, Code, Msg} for the status; {http, Status} when it is no answer about the
%% document (the worker consults later, never sends again blindly).
-spec answer(status | submit | consult | fetch, map(), pos_integer(), binary()) -> term().
answer(status, _, Http, _) when Http >= 200, Http < 300 -> {up, integer_to_binary(Http), <<"serviço em operação"/utf8>>};
answer(status, _, Http, _) -> {http, Http};
answer(Kind, Svc, Http, Body) when (Kind =:= submit orelse Kind =:= fetch), Http >= 200, Http < 300 ->
    case decode(Body) of
        #{} = J ->
            case {key(Svc, J), nfse_xml(Svc, J)} of
                {undefined, _} -> {http, Http};          % generated without telling the key: consulted by the DPS
                {Key, Xml} ->
                    Msg = case Kind of submit -> <<"NFS-e gerada"/utf8>>; fetch -> <<"NFS-e gerada (consulta)"/utf8>> end,
                    {{authorized, integer_to_binary(Http), Msg, Key}, case Xml of undefined -> Body; _ -> Xml end}
            end;
        _ -> {http, Http}
    end;
answer(submit, Svc, Http, Body) when Http >= 400, Http < 500 ->
    case decode(Body) of
        #{} = J ->
            {C, M} = first_error(Svc, J),
            %% "This DPS already became an NFS-e": no rejection — the note exists and is read by the consultation.
            Duplicate = case options(Svc) of
                            #{<<"duplicate_codes">> := L} when is_list(L) -> lists:member(C, L);
                            _ -> false
                        end,
            {case Duplicate of true -> {duplicate, C, M}; false -> {rejected, C, M} end, Body};
        _ -> {http, Http}
    end;
answer(consult, Svc, Http, Body) when Http >= 200, Http < 300 ->
    case decode(Body) of
        #{} = J ->
            case key(Svc, J) of
                undefined -> {{unavailable, integer_to_binary(Http), <<"consulta da DPS sem a chave da NFS-e"/utf8>>}, Body};
                Key -> {follow, fetch, Key}
            end;
        _ -> {http, Http}
    end;
answer(consult, _, 404, Body) ->
    %% The Sefin does not know the DPS: only now it is sent again (CA-072-01).
    {{not_found, <<"404">>, <<"DPS não encontrada na Sefin Nacional"/utf8>>}, Body};
answer(_, _, Http, _) -> {http, Http}.

%% Field names: the service's options (fields) first, the defaults after — the same names for the request and the
%% answers.
-spec field(map(), binary()) -> binary().
field(Svc, K) ->
    case options(Svc) of
        #{<<"fields">> := #{K := V}} when is_binary(V) -> V;
        _ -> maps:get(K, ?DEFAULT_FIELDS)
    end.

options(Svc) ->
    case maps:get(<<"options">>, Svc, #{}) of
        #{} = O -> O;
        _ -> #{}
    end.

key(Svc, J) -> str(get_any(J, [field(Svc, <<"key">>)])).

nfse_xml(Svc, J) ->
    case str(get_any(J, [field(Svc, <<"nfse">>)])) of
        undefined -> undefined;
        B64 -> try zlib:gunzip(base64:decode(B64)) catch _:_ -> undefined end
    end.

first_error(Svc, J) ->
    Errors = case get_any(J, [field(Svc, <<"errors">>)]) of
                 L when is_list(L) -> L;
                 #{} = One -> [One];
                 _ -> []
             end,
    case Errors of
        [#{} = E | _] ->
            Code = case str(get_any(E, [field(Svc, <<"code">>)])) of undefined -> <<"-">>; C -> C end,
            Text = case str(get_any(E, [field(Svc, <<"text">>)])) of
                       undefined -> <<"rejeitada sem descrição"/utf8>>;
                       T -> T
                   end,
            Msg = case str(get_any(E, [field(Svc, <<"detail">>)])) of
                      undefined -> Text;
                      <<>> -> Text;
                      D -> <<Text/binary, " — "/utf8, D/binary>>
                  end,
            {Code, Msg};
        _ -> {<<"-">>, <<"rejeitada sem a lista de erros"/utf8>>}
    end.

get_any(_, []) -> undefined;
get_any(J, [K | Ks]) ->
    case maps:get(K, J, undefined) of
        undefined -> get_any(J, Ks);
        null -> get_any(J, Ks);
        V -> V
    end.

str(B) when is_binary(B) -> B;
str(N) when is_integer(N) -> integer_to_binary(N);
str(_) -> undefined.

decode(<<>>) -> undefined;
decode(Body) ->
    try json:decode(Body) catch _:_ -> undefined end.
