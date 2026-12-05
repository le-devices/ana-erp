%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 080 (D4, RF-080-05; T-080-04): when the receipts worker runs — the decision is pure, the effects are not.
-module(ana_receipts_tests).
-include_lib("eunit/include/eunit.hrl").

idle() -> #{worker => undefined, again => false}.
busy() -> #{worker => make_ref(), again => false}.
leader() -> #{leader => true}.

wake_on_the_leader_starts_one_worker_test() ->
    ?assertMatch({start, #{again := false}}, ana_receipts:step(wake, idle(), leader())).

wake_on_a_follower_never_runs_test() ->
    ?assertEqual({wait, idle()}, ana_receipts:step(wake, idle(), #{leader => false})).

wake_while_running_runs_once_more_after_test() ->
    {wait, S = #{again := true}} = ana_receipts:step(wake, busy(), leader()),
    {wait, S} = ana_receipts:step(wake, S, leader()),                     % many wakes, one more run
    ?assertMatch({start, #{again := false}}, ana_receipts:step(done, S, leader())).

done_without_new_wake_stops_test() ->
    ?assertEqual({wait, idle()}, ana_receipts:step(done, busy(), leader())).

safety_timer_starts_only_when_a_mark_is_pending_test() ->
    ?assertEqual({wait, idle()}, ana_receipts:step(safety, idle(), #{leader => true, pending => false})),
    ?assertMatch({start, _}, ana_receipts:step(safety, idle(), #{leader => true, pending => true})),
    ?assertEqual({wait, idle()}, ana_receipts:step(safety, idle(), #{leader => false, pending => false})).

leadership_lost_while_running_does_not_run_again_test() ->
    {wait, S} = ana_receipts:step(wake, busy(), leader()),
    ?assertEqual({wait, idle()}, ana_receipts:step(done, S, #{leader => false})).
