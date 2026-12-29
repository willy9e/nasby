# Small helper that installs Nasby updates you approve in the web UI.
# Also works with the Docker of older NAS systems: tests/updater_dockers.sh tries them in CI.
FROM docker:29-cli
ARG SYSTEM=0
RUN echo "as of $SYSTEM" && apk add --no-cache git jq tzdata docker-cli-compose docker-cli-buildx
COPY updater.sh start_up.sh rename.sh /
CMD ["sh", "/updater.sh"]
