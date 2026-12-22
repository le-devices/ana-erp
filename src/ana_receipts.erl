%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 080 (D4, RF-080-05): stopped receipts are identified again when a fact unblocks them — a customer registered
%% with the payer's document, a payer associated, a block released, a bill issued — never by a click on each line.
%%
%% The facts mark the receipts in the database (narrow triggers, migration 105) and wake topic "receipts"; the
%% follow-up (ana_followup) runs finance.identify_receipts as the robot "system" on the leader until nothing is marked.
-module(ana_receipts).
-export([start_link/0, config/0, pending/0, step/3]).

-spec config() -> map().
config() ->
    #{topic => <<"receipts">>, program => <<"finance.identify_receipts">>, rounds => 20,   % 20 × 500 receipts per worker
      safety_ms => 300000, pending => "SELECT EXISTS (SELECT 1 FROM finance.receipt WHERE recheck) AS p"}.

start_link() -> ana_followup:start_link(?MODULE, config()).

-spec pending() -> boolean().
pending() -> ana_followup:pending(config()).

step(Event, S, Facts) -> ana_followup:step(Event, S, Facts).
