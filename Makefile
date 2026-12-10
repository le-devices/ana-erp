# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ANA ERP — atalhos de desenvolvimento
.PHONY: subir parar logs compilar eunit dialyzer licencas teste-runtime teste-integracao teste-trilhas teste-seguranca teste-estudio teste-cluster teste-caos teste-pg-ha testes limpar

subir:            ## sobe banco + núcleo
	docker compose up -d --build

parar:
	docker compose down

logs:
	docker compose logs -f ana

compilar:
	docker run --rm -v $(PWD):/app -w /app erlang:27 rebar3 compile

eunit:
	docker run --rm -v $(PWD):/app -w /app erlang:27 rebar3 eunit

dialyzer:
	docker run --rm -v $(PWD):/app -v ana-plt:/root/.cache/rebar3 -w /app erlang:27 rebar3 dialyzer

licencas:         ## linhas SPDX, licenças das dependências e credenciais desde dev (spec 066)
	python3 scripts/licensing_check.py all dev

teste-runtime:    ## runtime Python isolado (sem banco)
	python3 -m unittest discover -s tests/runtime -v

teste-integracao: ## requer `make subir`
	python3 -m unittest discover -s tests/integration -v

teste-trilhas:    ## trilhas de processo de ponta a ponta com as conciliações antes e depois (spec 042); requer `make subir`
	python3 -m unittest discover -s tests/trails -v

teste-seguranca:  ## ataques próprios do ANA (spec 084): superfície, matriz de autorização, objetos de outros, iscas; requer `make subir`
	tests/security/run.sh

teste-estudio:    ## contraste dos temas (WCAG), DOM real (jsdom) e todas as telas alcançáveis (spec 050) contra o Estúdio; requer `make subir` (outra porta: ANA_URL=http://localhost:8081)
	python3 tests/a11y/contrast.py
	docker run --rm --network host -e ANA_URL="$${ANA_URL:-http://localhost:8080}" -e ANA_ADMIN_PASSWORD \
	  -v $(PWD)/tests/studio:/t -v $(PWD):/repo:ro -w /t node:22-alpine \
	  sh -c "npm i --silent --no-save jsdom@24 >/dev/null 2>&1 && node conditions_test.mjs && node ux_check_test.mjs && node smoke.mjs && node crawl.mjs"

teste-cluster:    ## dois nós (sobe e remove o segundo nó)
	tests/cluster/run.sh

teste-caos:       ## dois nós + balanceador: falhas, queda de nó, rolling, banco, restauração
	tests/chaos/run.sh

teste-pg-ha:      ## PostgreSQL primário + réplica: troca real de primário
	tests/pg_ha/run.sh

pacote:           ## pacote de instalação para o cliente (ana-erp-<versão>.tar.gz, do commit atual)
	VSN=$$(sed -n 's/.*{vsn, *"\([^"]*\)".*/\1/p' src/ana.app.src | head -1); \
	git archive --format=tar.gz --prefix=ana-erp-$$VSN/ -o ana-erp-$$VSN.tar.gz HEAD && echo ana-erp-$$VSN.tar.gz

teste-instalacao: ## instala, atualiza e remove uma pilha de produção isolada (spec 036)
	tests/install/run.sh

testes: eunit teste-runtime teste-integracao teste-trilhas teste-seguranca teste-estudio teste-cluster teste-caos teste-pg-ha teste-instalacao

limpar:           ## apaga containers E dados
	docker compose down -v
