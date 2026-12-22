%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Message profile "nfe_soap" (spec 072, T-072-06): SOAP 1.2 as the NF-e web services (layout 4.00) — status of the
%% service, authorization of one document (synchronous batch of one) and consultation by access key — and the
%% standardized result (D1): authorized | rejected | processing | unavailable, with code, reason and protocol.
%% Phase 2 brings the layouts with validity in packages; this profile is what the simulator of phase 1 speaks.
-module(ana_gov_nfe).
-export([request/3, http/3, answer/4, status_result/1, submit_result/1, consult_result/1, deep/2]).

-define(SOAP, <<"http://www.w3.org/2003/05/soap-envelope">>).
-define(NFE, <<"http://www.portalfiscal.inf.br/nfe">>).
-define(WSDL, <<"http://www.portalfiscal.inf.br/nfe/wsdl/">>).

%% Service: the gov.service row (map with binary keys). Kind: status | submit | consult.
-spec request(status | submit | consult, map(), binary()) -> {binary(), [{binary(), binary()}], binary()}.
request(status, Svc, _) ->
    msg(maps:get(<<"status_url">>, Svc), <<"NFeStatusServico4">>, <<"nfeStatusServicoNF">>,
        <<"<consStatServ versao=\"4.00\" xmlns=\"", (?NFE)/binary, "\"><tpAmb>", (tp_amb(Svc))/binary, "</tpAmb><cUF>",
          (cuf(Svc))/binary, "</cUF><xServ>STATUS</xServ></consStatServ>">>);
request(submit, Svc, Signed) ->
    Lot = integer_to_binary(erlang:system_time(millisecond) rem 1000000000000000),
    msg(maps:get(<<"submit_url">>, Svc), <<"NFeAutorizacao4">>, <<"nfeAutorizacaoLote">>,
        <<"<enviNFe versao=\"4.00\" xmlns=\"", (?NFE)/binary, "\"><idLote>", Lot/binary, "</idLote><indSinc>1</indSinc>",
          (strip_decl(Signed))/binary, "</enviNFe>">>);
request(consult, Svc, Key) ->
    msg(maps:get(<<"consult_url">>, Svc), <<"NFeConsultaProtocolo4">>, <<"nfeConsultaNF">>,
        <<"<consSitNFe versao=\"4.00\" xmlns=\"", (?NFE)/binary, "\"><tpAmb>", (tp_amb(Svc))/binary,
          "</tpAmb><xServ>CONSULTAR</xServ><chNFe>", (esc(Key))/binary, "</chNFe></consSitNFe>">>).

%% The profile's contract with the worker (spec 059, etapa 2 — one per message profile, ana_gov_nfse the other):
%% http/3 gives the request {Method, Url, Headers, Body}; answer/4 reads the answer by the HTTP status: {Result, What to
%% archive}, {up | down, Code, Msg} for the status, or {http, Status} when it is no answer about the document.
-spec http(status | submit | consult, map(), binary()) -> {binary(), binary(), [{binary(), binary()}], binary()}.
http(Kind, Svc, Arg) ->
    {Url, Headers, Body} = request(Kind, Svc, Arg),
    {<<"POST">>, Url, Headers, Body}.

-spec answer(status | submit | consult, map(), pos_integer(), binary()) -> term().
answer(status, _, 200, Body) -> status_result(Body);
answer(submit, _, 200, Body) -> {submit_result(Body), Body};
answer(consult, _, 200, Body) -> {consult_result(Body), Body};
answer(_, _, Http, _) -> {http, Http}.

msg(Url, Wsdl, Op, Data) ->
    Body = <<"<?xml version=\"1.0\" encoding=\"UTF-8\"?><soap12:Envelope xmlns:soap12=\"", (?SOAP)/binary, "\">"
             "<soap12:Body><nfeDadosMsg xmlns=\"", (?WSDL)/binary, Wsdl/binary, "\">", Data/binary,
             "</nfeDadosMsg></soap12:Body></soap12:Envelope>">>,
    {Url, [{<<"Content-Type">>, <<"application/soap+xml; charset=utf-8; action=\"", (?WSDL)/binary, Wsdl/binary, "/",
                                  Op/binary, "\"">>}], Body}.

tp_amb(#{<<"environment">> := <<"production">>}) -> <<"1">>;
tp_amb(_) -> <<"2">>.

%% IBGE code of the state (cUF); a service may fix it in its options.
cuf(#{<<"options">> := #{<<"cuf">> := C}}) when is_binary(C) -> C;
cuf(#{<<"state">> := S}) when is_binary(S) ->
    Codes = #{<<"RO">> => 11, <<"AC">> => 12, <<"AM">> => 13, <<"RR">> => 14, <<"PA">> => 15, <<"AP">> => 16,
              <<"TO">> => 17, <<"MA">> => 21, <<"PI">> => 22, <<"CE">> => 23, <<"RN">> => 24, <<"PB">> => 25,
              <<"PE">> => 26, <<"AL">> => 27, <<"SE">> => 28, <<"BA">> => 29, <<"MG">> => 31, <<"ES">> => 32,
              <<"RJ">> => 33, <<"SP">> => 35, <<"PR">> => 41, <<"SC">> => 42, <<"RS">> => 43, <<"MS">> => 50,
              <<"MT">> => 51, <<"GO">> => 52, <<"DF">> => 53},
    integer_to_binary(maps:get(string:uppercase(S), Codes, 91));
cuf(_) -> <<"91">>.                                     % national environment

strip_decl(<<"<?xml", _/binary>> = X) ->
    {At, 2} = binary:match(X, <<"?>">>),
    string:trim(binary:part(X, At + 2, byte_size(X) - At - 2), leading);
strip_decl(X) -> X.

esc(B) -> binary:replace(binary:replace(binary:replace(B, <<"&">>, <<"&amp;">>, [global]), <<"<">>, <<"&lt;">>, [global]),
                         <<">">>, <<"&gt;">>, [global]).

%% ------------------------------------------------------------------ results

-type result() :: {authorized, binary(), binary(), binary()}     % code, reason, protocol
                | {rejected, binary(), binary()}
                | {processing, binary(), binary(), binary()}     % code, reason, receipt
                | {unavailable, binary(), binary()}
                | {not_found, binary(), binary()}
                | {duplicate, binary(), binary()}.

-spec status_result(binary()) -> {up | down, binary(), binary()}.
status_result(Body) ->
    case code(Body, <<"retConsStatServ">>) of
        {<<"107">> = C, M} -> {up, C, M};
        {C, M} -> {down, C, M}
    end.

%% The answer to an authorization: the protocol of the document decides; without it, the answer of the batch.
-spec submit_result(binary()) -> result().
submit_result(Body) ->
    case parse(Body) of
        error -> {unavailable, <<"-">>, <<"resposta ilegível do serviço"/utf8>>};
        {ok, Root} ->
            case deep(Root, <<"infProt">>) of
                undefined ->
                    {C, M} = code_of(deep(Root, <<"retEnviNFe">>)),
                    case C of
                        <<"103">> -> {processing, C, M, text(deep(Root, <<"nRec">>))};
                        <<"105">> -> {processing, C, M, text(deep(Root, <<"nRec">>))};
                        <<"204">> -> {duplicate, C, M};
                        <<"108">> -> {unavailable, C, M};
                        <<"109">> -> {unavailable, C, M};
                        <<"-">> -> {unavailable, C, M};
                        _ -> {rejected, C, M}
                    end;
                Prot -> protocol(Prot)
            end
    end.

-spec consult_result(binary()) -> result().
consult_result(Body) ->
    case parse(Body) of
        error -> {unavailable, <<"-">>, <<"resposta ilegível do serviço"/utf8>>};
        {ok, Root} ->
            case deep(Root, <<"infProt">>) of
                undefined ->
                    {C, M} = code_of(deep(Root, <<"retConsSitNFe">>)),
                    case C of
                        <<"217">> -> {not_found, C, M};
                        <<"105">> -> {processing, C, M, <<>>};
                        <<"108">> -> {unavailable, C, M};
                        <<"109">> -> {unavailable, C, M};
                        _ -> {unavailable, C, M}      % not an answer about the document: consult again later
                    end;
                Prot ->
                    case protocol(Prot) of
                        {duplicate, C, M} -> {unavailable, C, M};
                        R -> R
                    end
            end
    end.

protocol(InfProt) ->
    {C, M} = code_of(InfProt),
    case C of
        <<"100">> -> {authorized, C, M, text(ana_xml:find(InfProt, <<"nProt">>))};
        <<"150">> -> {authorized, C, M, text(ana_xml:find(InfProt, <<"nProt">>))};
        <<"204">> -> {duplicate, C, M};                % already received: the consultation tells the result
        _ -> {rejected, C, M}
    end.

code(Body, Root) ->
    case parse(Body) of
        {ok, R} -> code_of(deep(R, Root));
        error -> {<<"-">>, <<"resposta ilegível do serviço"/utf8>>}
    end.

code_of(undefined) -> {<<"-">>, <<"resposta sem situação"/utf8>>};
code_of(El) -> {text(ana_xml:find(El, <<"cStat">>)), text(ana_xml:find(El, <<"xMotivo">>))}.

parse(Body) ->
    case ana_xml:parse(Body) of
        {ok, R} -> {ok, R};
        _ -> error
    end.

text(undefined) -> <<>>;
text(El) -> string:trim(ana_xml:text(El)).

%% The first element with this local name, in document order, the element itself included.
-spec deep(ana_xml:element(), binary()) -> ana_xml:element() | undefined.
deep(El, Local) ->
    case ana_xml:find_scoped(El, fun(E) -> ana_xml:local(ana_xml:name(E)) =:= Local end) of
        {ok, Found, _} -> Found;
        not_found -> undefined
    end.
