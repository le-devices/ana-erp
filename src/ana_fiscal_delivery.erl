%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 059 (D7, RF-059-07; etapa 5): an authorized note is delivered by itself — the DANFSE and the XML in the
%% customer's folder (portal, navigation) and by e-mail to the taker. The authorization marks the note in the database
%% and wakes topic "fiscal" (migration 123); the follow-up (ana_followup) runs fiscal.deliver as the robot "system" on
%% the leader until nothing is left to deliver.
-module(ana_fiscal_delivery).
-export([start_link/0, config/0]).

-spec config() -> map().
config() ->
    #{topic => <<"fiscal">>, program => <<"fiscal.deliver">>, rounds => 20, safety_ms => 300000,
      pending => "SELECT EXISTS (SELECT 1 FROM fiscal.document WHERE status = 'authorized' AND delivered_at IS NULL "
                 "AND delivery_attempts < 3) AS p"}.

start_link() -> ana_followup:start_link(?MODULE, config()).
