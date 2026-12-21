FROM owasp/dependency-check:13.1.0@sha256:7b11ea0e9f693df5f1659ed2cc55efcced4febcf577f019aa0d43ccd89204a85

LABEL org.opencontainers.image.source="https://github.com/Disease-Prediction-ASET26/disease-prediction-ci"
# Keep the immutable seed separate from each scan's writable data.
COPY snapshot/ /opt/odc-snapshot/
USER 1000:1000
