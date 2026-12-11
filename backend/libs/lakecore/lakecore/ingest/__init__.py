"""Ingestão de APIs pela zona de pouso.

Fluxo: o extrator chama a API e salva cada página (NDJSON comprimido) no storage, gravando no
PostgreSQL de onde continuar; o carregador Spark lê as páginas em lotes grandes e grava na Delta.
Uma falha recomeça da última página salva, sem chamar a API de novo e sem duplicar linhas.
"""
