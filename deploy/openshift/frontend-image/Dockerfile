# Build context: this directory plus a prebuilt `dist/` (see deploy/openshift/redeploy.sh)
FROM docker.io/library/nginx:stable-alpine
COPY dist /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/nginx.conf.template
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh
ENV BACKEND_URL=http://mc-backend:8000
EXPOSE 8080
CMD ["/docker-entrypoint.sh"]
