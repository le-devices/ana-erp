%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% L-078: the target of a finding of the program checker is its stable fingerprint, not the line number.
-module(ana_advisor_tests).
-include_lib("eunit/include/eunit.hrl").

fingerprint_not_line_test() ->
    L = #{<<"fingerprint">> => <<"0123456789abcdef">>},
    T = ana_advisor:lint_target(<<"tax.engine">>, 556, <<"dynamic_sql">>, L),
    ?assertEqual(<<"tax.engine:dynamic_sql:0123456789abcdef">>, T),
    %% The same finding a few lines below (an edit above it) keeps its target.
    ?assertEqual(T, ana_advisor:lint_target(<<"tax.engine">>, 601, <<"dynamic_sql">>, L)).

lint_without_fingerprint_keeps_the_line_test() ->
    ?assertEqual(<<"x.y:12:sql_in_loop">>, ana_advisor:lint_target(<<"x.y">>, 12, <<"sql_in_loop">>, #{})),
    ?assertEqual(<<"x.y:12:sql_in_loop">>,
                 ana_advisor:lint_target(<<"x.y">>, 12, <<"sql_in_loop">>, #{<<"fingerprint">> => <<>>})).
