%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% L-097: a group's patterns restrict only routines marked restricted; the product's routines say it in the header.
-module(ana_seeds_tests).
-include_lib("eunit/include/eunit.hrl").

l_097_the_header_restricts_the_routine_test() ->
    Meta = ana_seeds:metadata(<<"# ana:description Ficha\n# ana:restricted yes\n# ana:category Pessoal\n">>),
    ?assert(ana_seeds:restricted(Meta)),
    ?assertNot(ana_seeds:restricted(ana_seeds:metadata(<<"# ana:description Aberta\n">>))),
    ?assertNot(ana_seeds:restricted(ana_seeds:metadata(<<"# ana:restricted no\n">>))).
