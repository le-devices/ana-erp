%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 072 (T-072-06): the standardized result read from the answers of an NF-e style service, and the backoff.
-module(ana_gov_tests).
-include_lib("eunit/include/eunit.hrl").

-define(ENV(Inner), <<"<soap:Envelope xmlns:soap=\"http://www.w3.org/2003/05/soap-envelope\"><soap:Body>"
                      "<nfeResultMsg xmlns=\"http://www.portalfiscal.inf.br/nfe/wsdl/NFeAutorizacao4\">", Inner/binary,
                      "</nfeResultMsg></soap:Body></soap:Envelope>">>).
-define(LOT(Stat, Rest), <<"<retEnviNFe versao=\"4.00\" xmlns=\"http://www.portalfiscal.inf.br/nfe\"><cStat>", Stat/binary,
                           "</cStat><xMotivo>m</xMotivo>", Rest/binary, "</retEnviNFe>">>).
prot(Stat, NProt) ->
    <<"<protNFe versao=\"4.00\"><infProt><chNFe>1</chNFe>",
      (case NProt of <<>> -> <<>>; _ -> <<"<nProt>", NProt/binary, "</nProt>">> end)/binary,
      "<cStat>", Stat/binary, "</cStat><xMotivo>Motivo ", Stat/binary, "</xMotivo></infProt></protNFe>">>.

submit_results_test() ->
    R = fun(X) -> ana_gov_nfe:submit_result(?ENV(X)) end,
    ?assertEqual({authorized, <<"100">>, <<"Motivo 100">>, <<"135">>}, R(?LOT(<<"104">>, (prot(<<"100">>, <<"135">>))))),
    ?assertEqual({rejected, <<"225">>, <<"Motivo 225">>}, R(?LOT(<<"104">>, (prot(<<"225">>, <<>>))))),
    ?assertEqual({duplicate, <<"204">>, <<"Motivo 204">>}, R(?LOT(<<"104">>, (prot(<<"204">>, <<>>))))),
    ?assertEqual({processing, <<"103">>, <<"m">>, <<"99">>}, R(?LOT(<<"103">>, <<"<infRec><nRec>99</nRec></infRec>">>))),
    ?assertEqual({unavailable, <<"108">>, <<"m">>}, R(?LOT(<<"108">>, <<>>))),
    ?assertEqual({rejected, <<"215">>, <<"m">>}, R(?LOT(<<"215">>, <<>>))),
    ?assertMatch({unavailable, _, _}, R(<<"<html>erro">>)).

consult_results_test() ->
    C = fun(Stat, Rest) -> ana_gov_nfe:consult_result(?ENV(<<"<retConsSitNFe xmlns=\"http://www.portalfiscal.inf.br/nfe\"><cStat>",
                                                             Stat/binary, "</cStat><xMotivo>m</xMotivo>", Rest/binary,
                                                             "</retConsSitNFe>">>)) end,
    ?assertEqual({authorized, <<"100">>, <<"Motivo 100">>, <<"7">>}, C(<<"100">>, prot(<<"100">>, <<"7">>))),
    ?assertEqual({not_found, <<"217">>, <<"m">>}, C(<<"217">>, <<>>)),
    ?assertEqual({rejected, <<"302">>, <<"Motivo 302">>}, C(<<"110">>, prot(<<"302">>, <<>>))),
    %% Anything else is not an answer about the document: consulted again later, never sent again.
    ?assertMatch({unavailable, _, _}, C(<<"656">>, <<>>)).

status_result_test() ->
    S = fun(Stat) -> ana_gov_nfe:status_result(?ENV(<<"<retConsStatServ xmlns=\"http://www.portalfiscal.inf.br/nfe\"><cStat>",
                                                     Stat/binary, "</cStat><xMotivo>x</xMotivo></retConsStatServ>">>)) end,
    ?assertEqual({up, <<"107">>, <<"x">>}, S(<<"107">>)),
    ?assertEqual({down, <<"108">>, <<"x">>}, S(<<"108">>)).

requests_carry_the_signed_document_without_its_declaration_test() ->
    Svc = #{<<"submit_url">> => <<"https://h/a">>, <<"environment">> => <<"homologation">>, <<"state">> => <<"SP">>,
            <<"options">> => #{}},
    {Url, [{<<"Content-Type">>, Ct}], Body} = ana_gov_nfe:request(submit, Svc, <<"<?xml version=\"1.0\"?>\n<NFe/>">>),
    ?assertEqual(<<"https://h/a">>, Url),
    ?assertMatch({_, _}, binary:match(Ct, <<"NFeAutorizacao4/nfeAutorizacaoLote">>)),
    ?assertMatch({_, _}, binary:match(Body, <<"<indSinc>1</indSinc><NFe/></enviNFe>">>)),
    {ok, _} = ana_xml:parse(Body),
    {_, _, Status} = ana_gov_nfe:request(status, Svc#{<<"status_url">> => <<"https://h/s">>}, <<>>),
    ?assertMatch({_, _}, binary:match(Status, <<"<tpAmb>2</tpAmb><cUF>35</cUF>">>)).

backoff_test() ->
    ?assertEqual([30, 120, 600, 1800, 1800], [ana_gov_worker:backoff_s(N) || N <- [1, 2, 3, 4, 9]]).

%% Spec 059 (fase 1, etapa 2): the national NFS-e's REST profile — the requests and the answers read by HTTP status, with
%% the JSON field names and the "already an NFS-e" codes as data of the service.
-define(NFSE_SVC, #{<<"submit_url">> => <<"https://h/sefin/nfse">>, <<"consult_url">> => <<"https://h/sefin/dps/">>,
                    <<"status_url">> => <<"https://h/sefin/parametros_municipais/3550308/convenio">>,
                    <<"options">> => #{}}).

gz64(Xml) -> base64:encode(zlib:gzip(Xml)).
js(Map) -> iolist_to_binary(json:encode(Map)).

nfse_requests_test() ->
    Svc = ?NFSE_SVC,
    {<<"POST">>, <<"https://h/sefin/nfse">>, Hs, Body} = ana_gov_nfse:http(submit, Svc, <<"<DPS/>">>),
    ?assertEqual(<<"application/json">>, proplists:get_value(<<"Content-Type">>, Hs)),
    #{<<"dpsXmlGZipB64">> := B64} = json:decode(Body),
    ?assertEqual(<<"<DPS/>">>, zlib:gunzip(base64:decode(B64))),
    ?assertMatch({<<"GET">>, <<"https://h/sefin/dps/DPS35503082">>, _, <<>>},
                 ana_gov_nfse:http(consult, Svc, <<"DPS35503082">>)),
    ?assertMatch({<<"GET">>, <<"https://h/sefin/nfse/355">>, _, <<>>}, ana_gov_nfse:http(fetch, Svc, <<"355">>)),
    ?assertMatch({<<"GET">>, <<"https://n/nfse/355">>, _, <<>>},
                 ana_gov_nfse:http(fetch, Svc#{<<"options">> => #{<<"nfse_url">> => <<"https://n/nfse">>}}, <<"355">>)),
    ?assertMatch({<<"GET">>, <<"https://h/sefin/parametros_municipais/3550308/convenio">>, _, <<>>},
                 ana_gov_nfse:http(status, Svc, <<>>)),
    %% Another name for the field, by data.
    {_, _, _, Body2} = ana_gov_nfse:http(submit, Svc#{<<"options">> => #{<<"fields">> => #{<<"dps">> => <<"dps">>}}},
                                         <<"<DPS/>">>),
    ?assertMatch(#{<<"dps">> := _}, json:decode(Body2)).

nfse_answers_test() ->
    Svc = ?NFSE_SVC,
    A = fun(Kind, Http, Body) -> ana_gov_nfse:answer(Kind, Svc, Http, Body) end,
    %% Generated: the access key is the protocol and the NFS-e itself (not the JSON) is what is archived.
    ?assertEqual({{authorized, <<"201">>, <<"NFS-e gerada"/utf8>>, <<"3550">>}, <<"<NFSe/>">>},
                 A(submit, 201, js(#{<<"chaveAcesso">> => <<"3550">>, <<"nfseXmlGZipB64">> => gz64(<<"<NFSe/>">>)}))),
    %% Generated without the key: no answer about the document — consulted, never sent again blindly.
    ?assertEqual({http, 200}, A(submit, 200, js(#{<<"outro">> => 1}))),
    ?assertEqual({{rejected, <<"E123">>, <<"Falha — no campo X"/utf8>>}, js(err(<<"E123">>))},
                 A(submit, 400, js(err(<<"E123">>)))),
    ?assertMatch({{rejected, <<"-">>, _}, _}, A(submit, 400, js(#{}))),
    ?assertEqual({http, 503}, A(submit, 503, <<>>)),
    ?assertEqual({http, 400}, A(submit, 400, <<"<html>">>)),
    %% "Already an NFS-e" by the service's codes: the consultation reads the note that exists.
    Dup = ana_gov_nfse:answer(submit, Svc#{<<"options">> => #{<<"duplicate_codes">> => [<<"E123">>]}}, 400,
                              js(err(<<"E123">>))),
    ?assertMatch({{duplicate, <<"E123">>, _}, _}, Dup),
    %% The consultation: the DPS known gives the key, read next; unknown is the only case that sends again.
    ?assertEqual({follow, fetch, <<"3550">>}, A(consult, 200, js(#{<<"chaveAcesso">> => <<"3550">>}))),
    ?assertMatch({{not_found, <<"404">>, _}, _}, A(consult, 404, <<>>)),
    ?assertEqual({http, 500}, A(consult, 500, <<>>)),
    ?assertMatch({{authorized, <<"200">>, _, <<"3550">>}, <<"<NFSe/>">>},
                 A(fetch, 200, js(#{<<"chaveAcesso">> => <<"3550">>, <<"nfseXmlGZipB64">> => gz64(<<"<NFSe/>">>)}))),
    ?assertEqual({http, 404}, A(fetch, 404, <<>>)),
    ?assertMatch({up, <<"200">>, _}, A(status, 200, <<"{}">>)),
    ?assertEqual({http, 502}, A(status, 502, <<>>)),
    %% Field names by data in the answers too.
    Named = Svc#{<<"options">> => #{<<"fields">> => #{<<"key">> => <<"chave">>}}},
    ?assertEqual({follow, fetch, <<"9">>}, ana_gov_nfse:answer(consult, Named, 200, js(#{<<"chave">> => <<"9">>}))).

err(Code) ->
    #{<<"erros">> => [#{<<"Codigo">> => Code, <<"Descricao">> => <<"Falha">>, <<"Complemento">> => <<"no campo X">>}]}.

nfe_profile_answers_keep_the_soap_reading_test() ->
    ?assertEqual({http, 500}, ana_gov_nfe:answer(submit, #{}, 500, <<>>)),
    ?assertMatch({{unavailable, _, _}, _}, ana_gov_nfe:answer(submit, #{}, 200, <<"<html>">>)),
    ?assertMatch({<<"POST">>, <<"https://h/s">>, _, _},
                 ana_gov_nfe:http(status, #{<<"status_url">> => <<"https://h/s">>, <<"environment">> => <<"homologation">>,
                                            <<"state">> => <<"SP">>, <<"options">> => #{}}, <<>>)).
