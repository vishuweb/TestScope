# TestScope with Java 17, Maven and Git.
#
#   docker build -t testscope .
#   docker run --rm -v "${PWD}:/work" testscope record
#
# A container limits what a project's tests can reach, but it is not a perfect sandbox. For code
# you do not trust, add --network none after the dependencies are cached, and mount no secrets.
FROM maven:3.9-eclipse-temurin-17 AS base
RUN apt-get update \
    && apt-get install --yes --no-install-recommends git python3 python3-venv \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/testscope && useradd --create-home --uid 1000 --non-unique tester
# The base image points this at /root, which the unprivileged user cannot write.
ENV MAVEN_CONFIG=/home/tester/.m2
WORKDIR /opt/source
COPY pyproject.toml README.md ./
COPY src ./src

# docker build --target test -t testscope-test . && docker run --rm testscope-test
FROM base AS test
RUN /opt/testscope/bin/pip install --no-cache-dir ".[dev,ai]"
COPY . .
RUN chown -R tester /opt/source
USER tester
CMD ["/opt/testscope/bin/python", "-m", "pytest", "-n", "4", "-p", "no:cacheprovider"]

FROM base AS final
RUN /opt/testscope/bin/pip install --no-cache-dir .
USER tester
# The mounted project usually belongs to another user, which Git refuses by default.
ENV GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/work
WORKDIR /work
ENTRYPOINT ["/opt/testscope/bin/testscope"]
