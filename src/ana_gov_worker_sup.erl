%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% One worker per government service (spec 072, T-072-06): started on demand by ana_gov, stopped when idle.
-module(ana_gov_worker_sup).
-behaviour(supervisor).
-export([start_link/0, start/1, init/1]).

start_link() -> supervisor:start_link({local, ?MODULE}, ?MODULE, []).

start(Service) -> supervisor:start_child(?MODULE, [Service]).

init([]) ->
    {ok, {#{strategy => simple_one_for_one, intensity => 20, period => 60},
          [#{id => worker, start => {ana_gov_worker, start_link, []}, restart => temporary}]}}.
