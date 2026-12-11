# Provedor de SAS da plataforma (credential vending) compilado contra o hadoop-azure da imagem
FROM eclipse-temurin:17-jdk AS lake-sas
ADD https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-azure/3.4.1/hadoop-azure-3.4.1.jar /cp/
COPY --from=apache/spark:4.0.1-python3 /opt/spark/jars/ /cp/
COPY lake-sas/ /src/
RUN cd /src && javac --release 17 -cp "/cp/*" -d /out lake/LakeSasTokenProvider.java && jar cf /lake-sas.jar -C /out .

# Spark 4 + Delta Lake + ABFS (ADLS Gen2) + drivers JDBC + Spark Connect + Kafka/Event Hubs + acelerador opcional
FROM apache/spark:4.0.1-python3
USER root
ARG MVN=https://repo1.maven.org/maven2
# acelerador nativo (experimental): none | comet | gluten
ARG ACCELERATOR=none
ARG COMET_VERSION=1.0.0
# Gluten não publica jar único no Maven para Spark 4.0: informe a URL do pacote (release do projeto ou build próprio)
ARG GLUTEN_JAR_URL=
RUN set -eux; cd /opt/spark/jars; \
  for j in \
    io/delta/delta-spark_2.13/4.0.0/delta-spark_2.13-4.0.0.jar \
    io/delta/delta-storage/4.0.0/delta-storage-4.0.0.jar \
    org/apache/hadoop/hadoop-azure/3.4.1/hadoop-azure-3.4.1.jar \
    org/wildfly/openssl/wildfly-openssl/1.1.3.Final/wildfly-openssl-1.1.3.Final.jar \
    org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar \
    com/microsoft/sqlserver/mssql-jdbc/12.8.1.jre11/mssql-jdbc-12.8.1.jre11.jar \
    com/mysql/mysql-connector-j/9.1.0/mysql-connector-j-9.1.0.jar \
    com/oracle/database/jdbc/ojdbc11/23.5.0.24.07/ojdbc11-23.5.0.24.07.jar \
    org/apache/spark/spark-sql-kafka-0-10_2.13/4.0.1/spark-sql-kafka-0-10_2.13-4.0.1.jar \
    org/apache/spark/spark-token-provider-kafka-0-10_2.13/4.0.1/spark-token-provider-kafka-0-10_2.13-4.0.1.jar \
    org/apache/kafka/kafka-clients/3.9.0/kafka-clients-3.9.0.jar \
    org/apache/commons/commons-pool2/2.12.0/commons-pool2-2.12.0.jar \
    org/apache/spark/spark-avro_2.13/4.0.1/spark-avro_2.13-4.0.1.jar ; \
  do curl -fsSLO "$MVN/$j"; done; \
  ls /opt/spark/jars | grep -i connect || echo "aviso: confira o jar do spark-connect"
RUN set -eux; mkdir -p /opt/accel; \
  if [ "$ACCELERATOR" = "comet" ]; then \
    curl -fsSL -o /opt/accel/accelerator.jar "$MVN/org/apache/datafusion/comet-spark-spark4.0_2.13/$COMET_VERSION/comet-spark-spark4.0_2.13-$COMET_VERSION.jar"; \
  elif [ "$ACCELERATOR" = "gluten" ]; then \
    test -n "$GLUTEN_JAR_URL" || (echo "informe GLUTEN_JAR_URL" && exit 1); \
    curl -fsSL -o /opt/accel/accelerator.jar "$GLUTEN_JAR_URL"; \
  fi; \
  echo "$ACCELERATOR" > /opt/accel/kind
RUN pip install --no-cache-dir pandas pyarrow "delta-spark==4.0.0"
COPY --from=lake-sas /lake-sas.jar /opt/spark/jars/lake-sas.jar
COPY spark-defaults.conf /opt/spark/conf/spark-defaults.conf
COPY entrypoint.sh /opt/lake-entrypoint.sh
RUN sed -i "s/\r$//" /opt/lake-entrypoint.sh /opt/spark/conf/spark-defaults.conf && chmod +x /opt/lake-entrypoint.sh && mkdir -p /data/lake && chown -R spark:spark /data /opt/spark/conf
USER spark
ENTRYPOINT ["/opt/lake-entrypoint.sh"]
