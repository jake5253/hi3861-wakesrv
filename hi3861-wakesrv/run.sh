#!/usr/bin/with-contenv bashio
# Start hi3861-wakesrv from the add-on options. The control API listens on
# the host's loopback only: Home Assistant (host network too) reaches it at
# http://127.0.0.1:<control_port>.

args=(--port "$(bashio::config 'keepalive_port')"
      --control "127.0.0.1:$(bashio::config 'control_port')")
if bashio::config.has_value 'bind'; then
	args+=(--bind "$(bashio::config 'bind')")
fi
if bashio::config.true 'verbose'; then
	args+=(-v)
fi
if bashio::config.has_value 'token'; then
	HI3861_WAKESRV_TOKEN="$(bashio::config 'token')"
	export HI3861_WAKESRV_TOKEN
fi

bashio::log.info "Starting hi3861-wakesrv ${args[*]}"
exec /usr/bin/hi3861-wakesrv "${args[@]}"
