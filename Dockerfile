FROM python:3-alpine

LABEL "org.opencontainers.image.source" "https://github.com/bentasker/forgejo_recurring_issue"

RUN pip install --no-cache-dir pyyaml requests \
    && mkdir /templates

COPY app /app

ENTRYPOINT []
CMD ["/app/create_issues.py"]
