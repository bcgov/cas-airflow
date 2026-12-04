from datetime import timedelta
from airflow.providers.smtp.notifications.smtp import send_smtp_notification

default_dag_args = {
    'owner': 'airflow',
    'depends_on_past': False,
    'on_failure_callback': [
        send_smtp_notification(
            to='ggircs@gov.bc.ca',
            subject='[Error] The dag {{ dag.dag_id }} failed',
            html_content='The Dag Run {{ dag_run.dag_run_id }} has failed. Please see the Airflow dashboard for details.',
        )
    ],
    'retries': 1,
    'retry_delay': timedelta(minutes=5),
    'catchup': False,
}
