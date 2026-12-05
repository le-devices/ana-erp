%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 081 (D2, CA-081-05): the core's restricted rule (ana_flows:condition/2) gives the answers of the cases every
%% evaluator shares — the runtime, util.conditions and the Studio read the same file.
-module(ana_conditions_cases_tests).
-include_lib("eunit/include/eunit.hrl").

cases() ->
    {ok, Bin} = file:read_file(filename:join([root(), "tests", "fixtures", "conditions_cases.json"])),
    maps:get(<<"cases">>, json:decode(Bin)).

%% rebar3 runs EUnit from the project root; the module may also live under _build.
root() ->
    case filelib:is_file("tests/fixtures/conditions_cases.json") of
        true -> ".";
        false -> filename:join(filename:dirname(code:which(?MODULE)), "../../../../..")
    end.

common_cases_test_() ->
    [{binary_to_list(maps:get(<<"name">>, C)),
      ?_assertEqual(maps:get(<<"expect">>, C),
                    ana_flows:condition(maps:get(<<"cond">>, C), maps:get(<<"facts">>, C)))}
     || C <- cases()].
