%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 072 (T-072-03): the XML parser, C14N 1.0 (the W3C recommendation's own examples) and the enveloped signature.
-module(ana_xmldsig_tests).
-include_lib("eunit/include/eunit.hrl").

c14n(Xml) ->
    {ok, Root} = ana_xml:parse(Xml),
    ana_xml:c14n(Root, []).

%% REC-xml-c14n-20010315, 3.3: start and end tags, namespaces and attribute order.
c14n_start_end_tags_test() ->
    In = <<"<doc>\n   <e1   />\n   <e2   ></e2>\n   <e3   name = \"elem3\"   id=\"elem3\"   />\n"
           "   <e4   name=\"elem4\"   id=\"elem4\"   ></e4>\n"
           "   <e5 a:attr=\"out\" b:attr=\"sorted\" attr2=\"all\" attr=\"I'm\"\n"
           "      xmlns:b=\"http://www.ietf.org\"\n      xmlns:a=\"http://www.w3.org\"\n      xmlns=\"http://example.org\"/>\n"
           "   <e6 xmlns=\"\" xmlns:a=\"http://www.w3.org\">\n      <e7 xmlns=\"http://www.ietf.org\">\n"
           "         <e8 xmlns=\"\" xmlns:a=\"http://www.w3.org\">\n"
           "            <e9 xmlns=\"\" xmlns:a=\"http://www.ietf.org\"/>\n"
           "         </e8>\n      </e7>\n   </e6>\n</doc>">>,
    Out = <<"<doc>\n   <e1></e1>\n   <e2></e2>\n   <e3 id=\"elem3\" name=\"elem3\"></e3>\n"
            "   <e4 id=\"elem4\" name=\"elem4\"></e4>\n"
            "   <e5 xmlns=\"http://example.org\" xmlns:a=\"http://www.w3.org\" xmlns:b=\"http://www.ietf.org\" "
            "attr=\"I'm\" attr2=\"all\" b:attr=\"sorted\" a:attr=\"out\"></e5>\n"
            "   <e6 xmlns:a=\"http://www.w3.org\">\n      <e7 xmlns=\"http://www.ietf.org\">\n"
            "         <e8 xmlns=\"\">\n            <e9 xmlns:a=\"http://www.ietf.org\"></e9>\n"
            "         </e8>\n      </e7>\n   </e6>\n</doc>">>,
    ?assertEqual(Out, c14n(In)).

%% REC-xml-c14n-20010315, 3.4: character references, CDATA and attribute normalization.
c14n_character_modifications_test() ->
    In = <<"<doc>\n   <text>First line&#x0d;&#10;Second line</text>\n   <value>&#x32;</value>\n"
           "   <compute><![CDATA[value>\"0\" && value<\"10\" ?\"valid\":\"error\"]]></compute>\n"
           "   <compute expr='value>\"0\" &amp;&amp; value&lt;\"10\" ?\"valid\":\"error\"'>valid</compute>\n"
           "   <norm attr=' &apos;   &#x20;&#13;&#xa;&#9;   &apos; '/>\n</doc>">>,
    Out = <<"<doc>\n   <text>First line&#xD;\nSecond line</text>\n   <value>2</value>\n"
            "   <compute>value&gt;\"0\" &amp;&amp; value&lt;\"10\" ?\"valid\":\"error\"</compute>\n"
            "   <compute expr=\"value>&quot;0&quot; &amp;&amp; value&lt;&quot;10&quot; ?&quot;valid&quot;:&quot;error&quot;\">"
            "valid</compute>\n   <norm attr=\" '    &#xD;&#xA;&#x9;   ' \"></norm>\n</doc>">>,
    ?assertEqual(Out, c14n(In)).

%% Prolog, comments and line endings outside and inside the root.
c14n_prolog_and_comments_test() ->
    In = <<"<?xml version=\"1.0\" encoding=\"UTF-8\"?>\r\n<!-- a -->\r\n<a>x<!-- b -->y\r\nz<?pi x?></a>\r\n<!-- c -->">>,
    ?assertEqual(<<"<a>xy\nz</a>">>, c14n(In)).

%% The subset rendered for a signature carries the namespaces of its ancestors (inclusive C14N).
c14n_subset_inherits_ancestor_namespaces_test() ->
    {ok, Root} = ana_xml:parse(<<"<r xmlns=\"urn:a\" xmlns:x=\"urn:x\"><b Id=\"k\" x:y=\"1\"><c/></b></r>">>),
    {ok, B, Scope} = ana_xml:find_by_id(Root, <<"k">>),
    ?assertEqual(<<"<b xmlns=\"urn:a\" xmlns:x=\"urn:x\" Id=\"k\" x:y=\"1\"><c></c></b>">>, ana_xml:c14n(B, Scope)).

parser_refuses_what_it_should_test() ->
    [?assertMatch({error, _}, ana_xml:parse(X)) ||
        X <- [<<"<!DOCTYPE a [<!ENTITY e \"x\">]><a>&e;</a>">>, <<"<a><b></a>">>, <<"<a x=1/>">>, <<"<a>&foo;</a>">>,
              <<"<a x=\"1\" x=\"2\"/>">>, <<"<a/><b/>">>, <<"<a>">>, <<"texto">>]].

%% ------------------------------------------------------------------ signature

keypair() ->
    #{cert := Cert, key := Key} = public_key:pkix_test_root_cert("ANA teste 072", [{key, {rsa, 2048, 65537}}]),
    {Cert, Key}.

-define(NFE, <<"<?xml version=\"1.0\" encoding=\"UTF-8\"?><NFe xmlns=\"http://www.portalfiscal.inf.br/nfe\">"
               "<infNFe Id=\"NFe35261212345678000195550010000000011000000019\" versao=\"4.00\">"
               "<ide><cUF>35</cUF><natOp>Venda de produção</natOp></ide><det nItem=\"1\"><prod><xProd>Placa &amp; caixa"
               "</xProd></prod></det></infNFe></NFe>">>).

sign_sibling_rsa_sha1_and_verify_test() ->
    {Cert, Key} = keypair(),
    {ok, Signed} = ana_xmldsig:sign(?NFE, <<"NFe35261212345678000195550010000000011000000019">>, Cert, Key, #{}),
    %% The signature comes right after infNFe, inside NFe, and the rest of the text is untouched.
    ?assertMatch({_, _}, binary:match(Signed, <<"</infNFe><Signature xmlns=\"http://www.w3.org/2000/09/xmldsig#\">">>)),
    ?assertMatch({_, _}, binary:match(Signed, <<"</Signature></NFe>">>)),
    ?assertMatch({_, _}, binary:match(Signed, <<"#rsa-sha1">>)),
    ?assertEqual(ok, ana_xmldsig:verify(Signed)),
    ?assertEqual(ok, ana_xmldsig:verify(Signed, Cert)).

sign_whole_document_rsa_sha256_and_verify_test() ->
    {Cert, Key} = keypair(),
    Doc = <<"<eSocial xmlns=\"http://www.esocial.gov.br/schema/evt/evtInfoEmpregador/v_S_01_02_00\" "
            "xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\"><evtInfoEmpregador Id=\"ID1\"><x>1</x>"
            "</evtInfoEmpregador></eSocial>">>,
    {ok, Signed} = ana_xmldsig:sign(Doc, <<>>, Cert, Key, #{alg => sha256}),
    ?assertMatch({_, _}, binary:match(Signed, <<"<Reference URI=\"\">">>)),
    ?assertMatch({_, _}, binary:match(Signed, <<"</Signature></eSocial>">>)),
    ?assertEqual(ok, ana_xmldsig:verify(Signed)).

sign_child_placement_test() ->
    {Cert, Key} = keypair(),
    Doc = <<"<lote xmlns:p=\"urn:p\"><evento Id=\"E1\"><p:a>1</p:a></evento></lote>">>,
    {ok, Signed} = ana_xmldsig:sign(Doc, <<"E1">>, Cert, Key, #{alg => sha256, placement => child}),
    ?assertMatch({_, _}, binary:match(Signed, <<"</p:a><Signature">>)),
    ?assertEqual(ok, ana_xmldsig:verify(Signed)).

tampering_is_detected_test() ->
    {Cert, Key} = keypair(),
    {ok, Signed} = ana_xmldsig:sign(?NFE, <<"NFe35261212345678000195550010000000011000000019">>, Cert, Key, #{}),
    Changed = binary:replace(Signed, <<"<cUF>35</cUF>">>, <<"<cUF>41</cUF>">>),
    ?assertEqual({error, digest_mismatch}, ana_xmldsig:verify(Changed)),
    %% Another certificate expected: refused even with a valid signature.
    {Other, _} = keypair(),
    ?assertEqual({error, other_certificate}, ana_xmldsig:verify(Signed, Other)),
    %% Signature value changed.
    [Before, After0] = binary:split(Signed, <<"<SignatureValue>">>),
    <<C, After/binary>> = After0,
    Bad = <<Before/binary, "<SignatureValue>", (if C =:= $A -> $B; true -> $A end), After/binary>>,
    ?assertMatch({error, _}, ana_xmldsig:verify(Bad)).

unknown_reference_test() ->
    {Cert, Key} = keypair(),
    ?assertEqual({error, {reference_not_found, <<"nada">>}}, ana_xmldsig:sign(?NFE, <<"nada">>, Cert, Key, #{})).

%% RNF-072-03: signing a 50-item document stays far below 150 ms (p95 of 50 runs; the battery measures 200).
sign_fifty_items_is_fast_test() ->
    {Cert, Key} = keypair(),
    Items = iolist_to_binary([io_lib:format("<det nItem=\"~b\"><prod><cProd>P~b</cProd><xProd>Item ~b</xProd>"
                                            "<qCom>1.0000</qCom><vProd>10.00</vProd></prod></det>", [N, N, N])
                              || N <- lists:seq(1, 50)]),
    Doc = <<"<NFe xmlns=\"http://www.portalfiscal.inf.br/nfe\"><infNFe Id=\"NFe1\" versao=\"4.00\">", Items/binary,
            "</infNFe></NFe>">>,
    Times = lists:sort([element(1, timer:tc(fun() -> {ok, _} = ana_xmldsig:sign(Doc, <<"NFe1">>, Cert, Key, #{}) end))
                        || _ <- lists:seq(1, 50)]),
    P95 = lists:nth(48, Times) / 1000,
    ?assert(P95 < 150).
