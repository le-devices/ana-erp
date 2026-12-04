%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% The key processes of the certificates (ana_gov_cert), started at the first use and stopped when idle (spec 072).
-module(ana_gov_cert_sup).
-behaviour(supervisor).
-export([start_link/0, start/1, init/1]).

start_link() -> supervisor:start_link({local, ?MODULE}, ?MODULE, []).

start(Id) -> supervisor:start_child(?MODULE, [Id]).

init([]) ->
    {ok, {#{strategy => simple_one_for_one, intensity => 20, period => 60},
          [#{id => cert, start => {ana_gov_cert, start_link, []}, restart => temporary}]}}.
