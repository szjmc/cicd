ARG JENKINS_IMAGE=jenkins/jenkins:lts-jdk21
FROM ${JENKINS_IMAGE}
USER root
COPY harbor-ca.crt /usr/local/share/ca-certificates/harbor.crt
RUN set -eu; . /etc/os-release; \
    echo "Jenkins base: $PRETTY_NAME"; \
    if [ "$ID" != debian ] || [ "$VERSION_CODENAME" = bullseye ]; then \
      echo 'Use a newer Debian-based Jenkins LTS JDK21 image' >&2; exit 1; \
    fi; \
    update-ca-certificates; \
    rm -rf /var/lib/apt/lists/*; \
    printf 'Acquire::Retries "3";\nAcquire::http::No-Cache "true";\nAPT::Update::Error-Mode "any";\n' > /etc/apt/apt.conf.d/90-cicd; \
    for file in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
      if [ -f "$file" ]; then sed -i 's|http://deb.debian.org/|https://deb.debian.org/|g;s|http://security.debian.org/|https://security.debian.org/|g' "$file"; fi; \
    done
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git python3 jq \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && . /etc/os-release \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian ${VERSION_CODENAME} stable" > /etc/apt/sources.list.d/docker.list \
    && apt-get update && apt-get install -y --no-install-recommends docker-ce-cli \
    && rm -rf /var/lib/apt/lists/*
RUN jenkins-plugin-cli --plugins workflow-aggregator git credentials-binding
USER jenkins
