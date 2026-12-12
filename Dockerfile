# Shared by the airflow and api services.
FROM apache/airflow:3.4.1-python3.13
COPY requirements.txt /requirements.txt
# Naming the Airflow version stops pip from changing it while resolving.
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /requirements.txt
# Fixed local login (admin / admin). Airflow generates a random password only if this file lacks one.
RUN echo '{"admin": "admin"}' > "${AIRFLOW_HOME}/simple_auth_manager_passwords.json.generated"
