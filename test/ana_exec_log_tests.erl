%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 079 (T-079-03): accumulation, exact counts, worst level and the limits the core applies.
-module(ana_exec_log_tests).
-include_lib("eunit/include/eunit.hrl").

add_all(Ms) ->
    lists:foldl(fun(D, L) -> element(2, ana_exec_log:add(D, L)) end, ana_exec_log:new(), Ms).

rf_079_01_levels_and_synonyms_test() ->
    ?assertEqual(<<"error">>, ana_exec_log:level(<<"Erro">>)),
    ?assertEqual(<<"warning">>, ana_exec_log:level(<<"aviso">>)),
    ?assertEqual(<<"warning">>, ana_exec_log:level(<<"warn">>)),
    ?assertEqual(<<"success">>, ana_exec_log:level(<<"sucesso">>)),
    ?assertEqual(<<"info">>, ana_exec_log:level(<<"qualquer">>)),
    ?assertEqual(<<"info">>, ana_exec_log:level(42)).

ca_079_01_counts_worst_and_document_test() ->
    L = add_all([#{<<"message">> => <<"a">>, <<"level">> => <<"warning">>},
                 #{<<"message">> => <<"b">>, <<"level">> => <<"erro">>, <<"object">> => <<"nfe">>,
                   <<"key">> => <<"3526">>, <<"detail">> => #{<<"codigo">> => 539}},
                 #{<<"message">> => <<"c">>, <<"level">> => <<"warning">>, <<"object">> => <<"nfe">>,
                   <<"key">> => <<"3526">>},
                 #{<<"message">> => <<"d">>}]),
    C = ana_exec_log:columns(ana_exec_log:summary([#{<<"label">> => <<"Processados">>, <<"value">> => 4}], L),
                             <<"ok">>),
    ?assertEqual(#{<<"warning">> => 2, <<"error">> => 1, <<"info">> => 1}, maps:get(level_counts, C)),
    ?assertEqual(<<"error">>, maps:get(worst_level, C)),
    [_, B, _, _] = Ms = maps:get(messages, C),
    ?assertEqual([<<"a">>, <<"b">>, <<"c">>, <<"d">>], [maps:get(<<"text">>, M) || M <- Ms]),
    ?assertMatch(#{<<"object">> := <<"nfe">>, <<"key">> := <<"3526">>, <<"detail">> := #{<<"codigo">> := 539}}, B),
    ?assertEqual([<<"nfe:3526">>], maps:get(doc_refs, C)),
    ?assertEqual([#{<<"label">> => <<"Processados">>, <<"value">> => 4}], maps:get(summary, C)).

no_messages_test() ->
    C = ana_exec_log:columns(ana_exec_log:new(), <<"ok">>),
    ?assertEqual(#{messages => null, level_counts => null, worst_level => null, summary => null, doc_refs => null}, C),
    %% A failed execution counts as an error even with no message.
    ?assertEqual(<<"error">>, maps:get(worst_level, ana_exec_log:columns(ana_exec_log:new(), <<"timeout">>))).

ca_079_02_cap_keeps_counts_exact_test() ->
    L = add_all([#{<<"message">> => integer_to_binary(I), <<"level">> => <<"info">>} || I <- lists:seq(1, 600)]
                ++ [#{<<"message">> => <<"late">>, <<"level">> => <<"error">>}]),
    C = ana_exec_log:columns(L, <<"ok">>),
    Ms = maps:get(messages, C),
    ?assertEqual(501, length(Ms)),
    ?assertEqual(#{<<"info">> => 600, <<"error">> => 1}, maps:get(level_counts, C)),
    ?assertEqual(<<"error">>, maps:get(worst_level, C)),
    Last = lists:last(Ms),
    ?assertEqual(<<"warning">>, maps:get(<<"level">>, Last)),
    ?assertNotEqual(nomatch, binary:match(maps:get(<<"text">>, Last), <<"mais 101">>)).

limits_on_text_detail_document_and_summary_test() ->
    Big = binary:copy(<<"é"/utf8>>, 3000),
    {M, _} = ana_exec_log:add(#{<<"message">> => Big, <<"object">> => binary:copy(<<"o">>, 100),
                                <<"key">> => binary:copy(<<"k">>, 300),
                                <<"detail">> => #{<<"x">> => binary:copy(<<"d">>, 5000)}}, ana_exec_log:new()),
    ?assertEqual(1000, string:length(maps:get(<<"text">>, M))),
    ?assertEqual(64, string:length(maps:get(<<"object">>, M))),
    ?assertEqual(200, string:length(maps:get(<<"key">>, M))),
    ?assertEqual(#{<<"truncated">> => true}, maps:get(<<"detail">>, M)),
    {Latin, _} = ana_exec_log:add(#{<<"message">> => <<"a", 233, "b">>}, ana_exec_log:new()),
    ?assertEqual(<<"aéb"/utf8>>, maps:get(<<"text">>, Latin)),
    L = ana_exec_log:summary([#{<<"label">> => integer_to_binary(I), <<"value">> => I} || I <- lists:seq(1, 30)],
                             ana_exec_log:new()),
    ?assertEqual(20, length(maps:get(summary, ana_exec_log:columns(L, <<"ok">>)))),
    %% Anything else as a summary is ignored, never a crash of the execution.
    ?assertEqual(L, ana_exec_log:summary(<<"x">>, L)).
