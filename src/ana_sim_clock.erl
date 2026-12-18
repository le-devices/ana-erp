%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%%
%% Spec 067 (D11, RF-067-12, T-067-13): the simulated clock of the weekly run. Only the weekly job prepares it: the
%% disposable stack runs under libfaketime (docker/sim-clock.yml), with the clock file in a directory shared by the
%% database and the core. The core moves the clock one calendar day per simulated day by writing the offset ("+Nd")
%% and waits until the database and the Erlang runtime see the new time; the programs read the same file through the
%% variables passed by ana_py (env/0). Nowhere else: without ANA_SIM_CLOCK_FILE, or in production, there is no clock.
-module(ana_sim_clock).

-export([available/0, advance/2, env/0]).

-define(WAIT_MS, 90000).
-define(VARS, ["LD_PRELOAD", "FAKETIME_TIMESTAMP_FILE", "FAKETIME_DONT_FAKE_MONOTONIC", "FAKETIME_CACHE_DURATION",
               "FAKETIME_DISABLE_SHM"]).

-spec available() -> boolean().
available() ->
    file() =/= false andalso ana_instance:role() =/= <<"production">>.

%% The variables the programs need to see the same clock; nothing when there is no clock (the environment of the
%% programs stays clean, spec 084).
-spec env() -> [{string(), string()}].
env() ->
    case available() of
        true -> [{K, V} || K <- ?VARS, V <- [os:getenv(K)], is_list(V), V =/= ""];
        false -> []
    end.

%% Moves the clock from offset From to offset To (days ahead of the real clock) and waits until the database and the
%% runtime are there. The file is replaced at once (written aside, then renamed): libfaketime never reads half of it.
-spec advance(non_neg_integer(), non_neg_integer()) -> ok | {error, term()}.
advance(From, To) when To >= From ->
    case file() of
        false -> {error, clock_unavailable};
        File ->
            Before = db_epoch(),
            Tmp = File ++ ".tmp",
            ok = file:write_file(Tmp, io_lib:format("+~bd~n", [To])),
            ok = file:change_mode(Tmp, 8#644),
            ok = file:rename(Tmp, File),
            Target = Before + (To - From) * 86400 - 60,
            wait(Target, erlang:monotonic_time(millisecond) + ?WAIT_MS)
    end.

file() ->
    case os:getenv("ANA_SIM_CLOCK_FILE") of
        false -> false;
        "" -> false;
        F -> F
    end.

db_epoch() ->
    {ok, #{<<"e">> := E}} = ana_db:one("SELECT extract(epoch FROM clock_timestamp())::bigint AS e", []),
    E.

wait(Target, Until) ->
    Db = db_epoch(),
    Vm = erlang:system_time(second),
    case Db >= Target andalso Vm >= Target of
        true ->
            timer:sleep(3000),                    % the programs' own reading of the file (FAKETIME_CACHE_DURATION=1)
            ok;
        false ->
            case erlang:monotonic_time(millisecond) > Until of
                true -> {error, {clock_not_seen, #{target => Target, db => Db, vm => Vm}}};
                false -> timer:sleep(500), wait(Target, Until)
            end
    end.
