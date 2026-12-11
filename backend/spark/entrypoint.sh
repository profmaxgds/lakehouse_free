#!/bin/bash
# Papéis: master | worker | connect
set -e
ROLE="${1:-connect}"
CONF=/opt/spark/conf/spark-defaults.conf

# ADLS com Workload Identity / Managed Identity configurado no servidor (notebooks e jobs herdam)
if [ -n "$LAKE_ADLS_ACCOUNT" ] && ! grep -q "$LAKE_ADLS_ACCOUNT" "$CONF"; then
  H="$LAKE_ADLS_ACCOUNT.dfs.core.windows.net"
  {
    echo "spark.hadoop.fs.azure.account.auth.type.$H OAuth"
    echo "spark.hadoop.fs.azure.account.oauth.provider.type.$H ${LAKE_ADLS_PROVIDER:-org.apache.hadoop.fs.azurebfs.oauth2.WorkloadIdentityTokenProvider}"
    [ -n "$AZURE_CLIENT_ID" ] && echo "spark.hadoop.fs.azure.account.oauth2.client.id.$H $AZURE_CLIENT_ID"
    [ -n "$AZURE_TENANT_ID" ] && echo "spark.hadoop.fs.azure.account.oauth2.msi.tenant.$H $AZURE_TENANT_ID"
    [ -n "$AZURE_FEDERATED_TOKEN_FILE" ] && echo "spark.hadoop.fs.azure.account.oauth2.token.file.$H $AZURE_FEDERATED_TOKEN_FILE"
    if [ -n "$AZURE_CLIENT_SECRET" ]; then  # Service Principal (dev no Mac)
      echo "spark.hadoop.fs.azure.account.oauth2.client.secret.$H $AZURE_CLIENT_SECRET"
      echo "spark.hadoop.fs.azure.account.oauth2.client.endpoint.$H https://login.microsoftonline.com/$AZURE_TENANT_ID/oauth2/token"
    fi
  } >> "$CONF"
fi

# Acelerador nativo (experimental). A imagem precisa ter sido construída com ACCELERATOR=comet|gluten;
# LAKE_ACCELERATOR=off desliga sem reconstruir. Operações não suportadas voltam sozinhas para o Spark normal.
ACCEL_BUILT="$(cat /opt/accel/kind 2>/dev/null || echo none)"
ACCEL="${LAKE_ACCELERATOR:-$ACCEL_BUILT}"
if [ "$ACCEL" != "off" ] && [ "$ACCEL" != "none" ] && [ -f /opt/accel/accelerator.jar ] && ! grep -q "lake-accelerator" "$CONF"; then
  {
    echo "# lake-accelerator: $ACCEL"
    echo "spark.driver.extraClassPath /opt/accel/accelerator.jar"
    echo "spark.executor.extraClassPath /opt/accel/accelerator.jar"
    echo "spark.memory.offHeap.enabled true"
    echo "spark.memory.offHeap.size ${LAKE_ACCELERATOR_OFFHEAP:-2g}"
    if [ "$ACCEL" = "comet" ]; then
      echo "spark.plugins org.apache.spark.CometPlugin"
      echo "spark.shuffle.manager org.apache.spark.sql.comet.execution.shuffle.CometShuffleManager"
      echo "spark.comet.enabled true"
      echo "spark.comet.exec.enabled true"
      echo "spark.comet.exec.shuffle.enabled true"
      echo "spark.comet.explainFallback.enabled true"
    elif [ "$ACCEL" = "gluten" ]; then
      echo "spark.plugins org.apache.gluten.GlutenPlugin"
      echo "spark.shuffle.manager org.apache.spark.shuffle.sort.ColumnarShuffleManager"
      echo "spark.gluten.enabled true"
    fi
  } >> "$CONF"
  echo "acelerador nativo ativo: $ACCEL"
fi

case "$ROLE" in
  master)
    exec /opt/spark/bin/spark-class org.apache.spark.deploy.master.Master --host 0.0.0.0 --port 7077 --webui-port 8081 ;;
  worker)
    exec /opt/spark/bin/spark-class org.apache.spark.deploy.worker.Worker \
      --cores "${SPARK_WORKER_CORES:-2}" --memory "${SPARK_WORKER_MEMORY:-4g}" --webui-port 8082 "${SPARK_MASTER_URL:-spark://spark-master:7077}" ;;
  connect)
    export SPARK_NO_DAEMONIZE=1
    exec /opt/spark/sbin/start-connect-server.sh \
      --master "${SPARK_MASTER_URL:-spark://spark-master:7077}" \
      --conf spark.driver.memory="${SPARK_DRIVER_MEMORY:-2g}" \
      --conf spark.executor.memory="${SPARK_EXECUTOR_MEMORY:-3g}" \
      --conf spark.cores.max="${SPARK_CORES_MAX:-8}" \
      --conf spark.driver.host="${SPARK_DRIVER_HOST:-$(hostname -i | awk '{print $1}')}" \
      $SPARK_CONNECT_EXTRA_ARGS ;;
  *) exec "$@" ;;
esac
