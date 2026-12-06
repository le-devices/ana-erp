// SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
// SPDX-License-Identifier: AGPL-3.0-or-later
// Spec 081 (D2, CA-081-05): the Studio's evaluator (AnaConditions.holds) gives the answers of the cases every
// evaluator shares — the core, the runtime and util.conditions read the same file. Runs without a server.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const here = dirname(fileURLToPath(import.meta.url));
const root = [join(here, "..", ".."), "/repo"].find((d) => { try { readFileSync(join(d, "priv/www/conditions.js")); return true; } catch { return false; } });
const window = { AnaUI: { el: () => ({}) } };
vm.runInNewContext(readFileSync(join(root, "priv/www/conditions.js"), "utf8"), { window });
const { cases } = JSON.parse(readFileSync(join(root, "tests/fixtures/conditions_cases.json"), "utf8"));
const wrong = cases.filter((c) => window.AnaConditions.holds(c.cond, c.facts) !== c.expect);
for (const c of wrong) console.error(`✘ ${c.name}: esperado ${c.expect}`);
if (wrong.length) process.exit(1);
console.log(`✔ condições na tela: ${cases.length} casos iguais aos do núcleo e do runtime`);
