FROM apache/airflow:3.4.1

COPY --chown=airflow:root ./dags /opt/airflow/dags
