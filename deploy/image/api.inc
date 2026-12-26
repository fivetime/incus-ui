# Inside the location of the API, after everything that may refuse a request.
proxy_pass http://incus;
proxy_http_version 1.1;
proxy_set_header Host $http_host;
proxy_set_header Upgrade $http_upgrade;
proxy_set_header Connection $connection_upgrade;

# Consoles and events stay open, images and backups are large.
proxy_read_timeout 1d;
proxy_send_timeout 1d;
proxy_buffering off;
proxy_request_buffering off;
client_max_body_size 0;
