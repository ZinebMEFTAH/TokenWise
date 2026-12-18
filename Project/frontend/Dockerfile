# This nginx image runs as a normal user and listens on 8080 instead of 80
FROM nginxinc/nginx-unprivileged:stable-alpine

COPY index.html app.js style.css /usr/share/nginx/html/

EXPOSE 8080
