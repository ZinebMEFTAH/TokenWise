FROM nginx:stable-alpine

# Get the latest security fixes
RUN apk upgrade --no-cache

# Port 8080 and a pid file in /tmp, so nginx can run as a normal user
RUN sed -i 's/listen       80;/listen       8080;/' /etc/nginx/conf.d/default.conf && \
    sed -i 's#/run/nginx.pid#/tmp/nginx.pid#; /^user /d' /etc/nginx/nginx.conf && \
    chown -R nginx /var/cache/nginx

COPY index.html app.js style.css /usr/share/nginx/html/

USER nginx

EXPOSE 8080
