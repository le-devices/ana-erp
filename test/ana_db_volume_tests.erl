%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 083 (D9, T-083-08): a statement that calls a function listed as "volume" marks the loan for the analysis.
-module(ana_db_volume_tests).
-include_lib("eunit/include/eunit.hrl").

calls_volume_test_() ->
    P = ana_db:volume_pattern([<<"carbon.refresh">>, <<"analytics.refresh">>]),
    [?_assert(ana_db:calls_volume(<<"SELECT carbon.refresh($1)">>, P)),
     ?_assert(ana_db:calls_volume([<<"SELECT analytics.refresh(">>, <<"$1) AS r">>], P)),
     ?_assertNot(ana_db:calls_volume(<<"SELECT * FROM carbon.refresh_state">>, P)),     % a table, not the call
     ?_assertNot(ana_db:calls_volume(<<"SELECT carbon.month_facts($1)">>, P)),
     ?_assertNot(ana_db:calls_volume(<<"SELECT carbon.refresh($1)">>, none)),           % no list: nothing is marked
     ?_assertEqual(none, ana_db:volume_pattern([]))].

%% The list shipped with the core reads, and its volume functions are the ones the pattern finds.
shipped_list_test() ->
    %% rebar3 runs EUnit from the project root; otherwise the application's own priv.
    {ok, B} = case file:read_file("priv/bulk_writing_functions.json") of
        {ok, _} = Ok -> Ok;
        _ -> file:read_file(filename:join(code:priv_dir(ana), "bulk_writing_functions.json"))
    end,
    #{<<"functions">> := Fs} = json:decode(B),
    Volume = [N || {N, #{<<"kind">> := <<"volume">>}} <- maps:to_list(Fs)],
    ?assert(lists:member(<<"analytics.refresh">>, Volume)),
    P = ana_db:volume_pattern(Volume),
    [?assert(ana_db:calls_volume(<<"SELECT ", N/binary, "($1)">>, P)) || N <- Volume],
    ?assertEqual([], [N || {N, F} <- maps:to_list(Fs), not is_map(F) orelse maps:get(<<"reason">>, F, <<>>) =:= <<>>]).
