%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 081 (RF-081-06): the assistant is told the declared rules — limits as JSON Schema, conditions in words.
-module(ana_assistant_schema_tests).
-include_lib("eunit/include/eunit.hrl").

params() ->
    #{<<"delivery">> => #{<<"type">> => <<"str">>, <<"label">> => <<"entrega">>},
      <<"carrier">> => #{<<"type">> => <<"str">>, <<"label">> => <<"transportadora">>,
                         <<"show_when">> => [#{<<"field">> => <<"delivery">>, <<"op">> => <<"=">>, <<"value">> => <<"transport">>}],
                         <<"required_when">> => [#{<<"field">> => <<"delivery">>, <<"op">> => <<"=">>, <<"value">> => <<"transport">>}],
                         <<"max_length">> => 60, <<"pattern">> => <<"[A-Za-z ]+">>},
      <<"qty">> => #{<<"type">> => <<"int">>, <<"label">> => <<"quantidade">>, <<"min">> => 1, <<"max">> => 99},
      <<"end">> => #{<<"type">> => <<"date">>, <<"label">> => <<"fim">>, <<"min">> => #{<<"field">> => <<"start">>}},
      <<"codes">> => #{<<"type">> => <<"range">>, <<"label">> => <<"códigos"/utf8>>}}.

limits_as_json_schema_test() ->
    #{<<"properties">> := P} = ana_assistant:schema(params()),
    ?assertMatch(#{<<"minimum">> := 1, <<"maximum">> := 99, <<"type">> := <<"integer">>}, maps:get(<<"qty">>, P)),
    ?assertMatch(#{<<"maxLength">> := 60, <<"pattern">> := <<"[A-Za-z ]+">>}, maps:get(<<"carrier">>, P)),
    ?assertMatch(#{<<"type">> := <<"object">>}, maps:get(<<"codes">>, P)).

conditions_in_words_test() ->
    #{<<"properties">> := #{<<"carrier">> := #{<<"description">> := D}, <<"end">> := #{<<"description">> := E}}} =
        ana_assistant:schema(params()),
    ?assertNotEqual(nomatch, binary:match(D, <<"só vale quando delivery = \"transport\""/utf8>>)),
    ?assertNotEqual(nomatch, binary:match(D, <<"obrigatório quando"/utf8>>)),
    ?assertNotEqual(nomatch, binary:match(E, <<"não menor que start"/utf8>>)).
