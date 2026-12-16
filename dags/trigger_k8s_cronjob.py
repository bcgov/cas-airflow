from kubernetes.client.models.v1_cron_job import V1CronJob

from utils.backoff import retry_with_backoff
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
import json
import datetime
import time
import logging
from typing import Literal

# Retrieves a cron_job by name & namespace
def get_cronjob(cronjob_name, namespace, batchApi: client.BatchV1Api) -> V1CronJob | Literal[False]:
    try:
        cronjobs = batchApi.list_namespaced_cron_job(namespace).items
        for job in cronjobs:
            # cronjob names must be unique
            if job.metadata and job.metadata.name == cronjob_name:
                return job
    except ApiException as e:
        logging.critical(
            "Exception when calling BatchV1Api->list_namespaced_cron_job: {}".format(e))
    return False

# Get the pod name for the newly created job
def get_pod_name(namespace, pod_label_selector, core_v1):
    pods_list = core_v1.list_namespaced_pod(
        namespace, label_selector=pod_label_selector, timeout_seconds=10)
    pod_name = pods_list.items[0].metadata.name
    return pod_name


# Creates a job from a cronjob job_template
def trigger_k8s_cronjob(cronjob_name, namespace, dry_run=False):
    try:
        config.load_incluster_config()
    except:
        config.load_kube_config()

    api = client.BatchV1Api()
    cronjob = get_cronjob(cronjob_name, namespace, api)

    if cronjob != False and cronjob.spec.job_template.metadata and cronjob.metadata:
        date_str = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        # Change the name of the job to be created to show that it was manually created at time: date_str
        cronjob.spec.job_template.metadata.name = f"{date_str}{cronjob.metadata.name}"[:63]

        # job_template = cronjob.spec.job_template

        try:
            if cronjob.metadata.name and cronjob.metadata.uid:
            # Create an OwnerReference object and add it to the metadata.owner_references list
                owner_reference = client.V1OwnerReference(
                  api_version=cronjob.api_version or 'batch/v1',
                  controller=True,
                  kind=cronjob.kind or 'CronJob',
                  name=cronjob.metadata.name,
                  uid=cronjob.metadata.uid
                )
                cronjob.spec.job_template.metadata.owner_references = [owner_reference]
            else:
                raise Exception('Missing metadata')
        except ApiException as e:
            logging.critical(
                "Exception when calling BatchV1Api->create_namespaced_job: %s\n" % e)
            logging.critical(
              "owner_reference: %s\n" % owner_reference
            )
            logging.critical(
              "cronjob: %s\n" % cronjob
            )

        try:
            job = client.V1Job(
                api_version="batch/v1",
                kind="Job",
                metadata=cronjob.spec.job_template.metadata,
                spec=cronjob.spec.job_template.spec
            )
            # Create a job from the job_template of the cronjob
            created_job = api.create_namespaced_job(
                namespace=namespace, body=job, dry_run="All" if dry_run else None)
        except ApiException as e:
            logging.critical(
                "Exception when calling BatchV1Api->create_namespaced_job: %s\n" % e)

        if dry_run:
            # Serialize the server-validated V1Job object to clean JSON
            sanitized = api.api_client.sanitize_for_serialization(created_job)
            return json.dumps(sanitized, indent=2, default=str)

        # Get the uid from the newly created job
        controllerUid = created_job.metadata.uid

        core_v1 = client.CoreV1Api()

        # Create a label_selector from the job's UID
        pod_label_selector = "controller-uid=" + controllerUid

         # Wait a bit initially for the job to be created
        time.sleep(10)
        pod_name = retry_with_backoff(lambda: get_pod_name(namespace, pod_label_selector, core_v1))

        try:
            # Get the status of the newly created job
            status = core_v1.read_namespaced_pod_status(
                pod_name, namespace).status.phase
        except ApiException as e:
            logging.critical(
                "Exception when calling CoreV1Api->read_namespaced_pod_status: %s\n" % e)

        # Sleep while the pod has not completed, break on Failed or Succeeded status
        pending_statuses = ['Pending', 'Running', 'Unknown']
        while status in pending_statuses:
            try:
                status = core_v1.read_namespaced_pod_status(
                    pod_name, namespace).status.phase
                logging.critical('Current Status: ' + status)
                if status == 'Succeeded' or status == 'Failed':
                    break
                logging.critical('sleeping')
                time.sleep(5)
            except ApiException as e:
                logging.critical(
                    "Exception when calling CoreV1Api->read_namespaced_pod_status: %s\n" % e)
                break

        try:
            # Retrieve and print the log from the finished pod
            pod_log = core_v1.read_namespaced_pod_log(
                name=pod_name, namespace=namespace, pretty=True, timestamps=True)
            logging.critical(pod_log)
        except ApiException as e:
            logging.critical(
                "Exception when calling CoreV1Api->read_namespaced_pod_log: %s\n" % e)
        logging.critical(status)
        # Return True if status='Succeeded', False if 'Failed'
        if status == 'Succeeded':
            return 'Job Succeeded'
        raise Exception('Job Failed')

    # get_cronjob() returned False
    else:
        raise Exception("Could not find cronjob or metadata malformed")
