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
