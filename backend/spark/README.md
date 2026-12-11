# Serviço spark

Imagem `apache/spark:4.0.1-python3` com Delta Lake 4.0, ABFS (ADLS Gen2), drivers JDBC, Kafka/Event Hubs,
Avro, o provedor de SAS da plataforma (`lake-sas/`) e o acelerador nativo opcional (Comet ou Gluten).
A mesma imagem roda os papéis `master`, `worker` e `connect` (`entrypoint.sh`).

- Imagem: `docker build -t lakehouse/spark:4.0.1 .` (contexto: esta pasta)
- Acelerador: `--build-arg ACCELERATOR=comet` (ou `gluten` + `GLUTEN_JAR_URL`)
