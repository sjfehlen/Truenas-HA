"""TrueNAS API - Updated for TrueNAS v25.10.2 API Specifications.

This module provides a WebSocket-based API client for TrueNAS SCALE v25.10.2.
The API uses JSON-RPC 2.0 over WebSocket connections.

API Documentation: https://www.truenas.com/docs/api/
"""

from logging import getLogger
from threading import Lock
from time import monotonic
from typing import Any

import ssl
import json
from websockets.sync.client import connect, ClientConnection

_LOGGER = getLogger(__name__)


# ---------------------------
#   TrueNASAPI
# ---------------------------
class TrueNASAPI(object):
    """Handle all communication with TrueNAS using the v25.10.2 API specification.
    
    This client connects to TrueNAS SCALE v25.10.2 via WebSocket and uses JSON-RPC 2.0
    for method calls. The API endpoint is: wss://<host>/api/current
    
    Key API Methods (as per v25.10.2 documentation):
    - system.info: Returns basic system information
    - interface.query: Query network interfaces
    - disk.query: Query disk information
    - pool.query: Query storage pools
    - pool.dataset.query: Query datasets
    - virt.instance.query: Query virtual machines (VMs)
    - app.query: Query installed applications
    - service.query: Query system services
    - cloudsync.query: Query cloud sync tasks
    - replication.query: Query replication tasks
    - pool.snapshottask.query: Query snapshot tasks
    - update.status: Check for system updates
    - core.get_jobs: Get job status
    - reporting.netdata_get_data: Get performance metrics
    - disk.temperature_alerts: Get disk temperature data
    - boot.get_state: Get boot pool state
    """

    _ws: ClientConnection

    def __init__(
        self,
        host: str,
        api_key: str,
        verify_ssl: bool = True,
    ) -> None:
        """Initialize the TrueNAS API client.

        Args:
            host: TrueNAS hostname or IP address (optionally with http:// or https:// prefix)
            api_key: API key for authentication (generated in TrueNAS UI)
            verify_ssl: Whether to verify SSL certificates
        """
        # Parse protocol from host if specified
        use_ssl = True  # Default to HTTPS
        clean_host = host

        if host.lower().startswith("https://"):
            use_ssl = True
            clean_host = host[8:]  # Remove "https://"
        elif host.lower().startswith("http://"):
            use_ssl = False
            clean_host = host[7:]  # Remove "http://"

        self._host = clean_host
        self._api_key = api_key
        self._ssl_verify = verify_ssl
        self._use_ssl = use_ssl

        # Build WebSocket URL based on protocol
        ws_protocol = "wss" if use_ssl else "ws"
        self._url = f"{ws_protocol}://{self._host}/api/current"

        self._ssl_context = None

        self.lock = Lock()
        self._connected = False
        self._error = ""
        self._error_logged = False

    # ---------------------------
    #   _build_ssl_context
    # ---------------------------
    def _build_ssl_context(self) -> ssl.SSLContext:
        """Create the SSL context. Loads CA certificates from disk, so call it
        from an executor thread, not the event loop.
        """
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if self._ssl_verify:
            context.load_default_certs()
            context.check_hostname = True
            context.verify_mode = ssl.CERT_REQUIRED
        else:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        return context

    # ---------------------------
    #   connect
    # ---------------------------
    def connect(self) -> bool:
        """Establish WebSocket connection and authenticate.
        
        Connection process:
        1. Open WebSocket connection to wss://<host>/api/current
        2. Authenticate using auth.login_with_api_key method
        3. Receive authentication response
        
        Returns:
            bool: True if connected and authenticated successfully
        """
        with self.lock:
            self._connected = False
            self._error = ""

            if self._use_ssl and self._ssl_context is None:
                self._ssl_context = self._build_ssl_context()

            try:
                # Build connection parameters
                connection_kwargs = {
                    "max_size": 16777216,
                    "ping_interval": 20,
                    "open_timeout": 10,  # 10 second timeout for connection
                }

                # Only add SSL parameters if using HTTPS
                if self._use_ssl:
                    connection_kwargs["ssl"] = self._ssl_context
                    # Explicitly disable SNI when not verifying SSL to prevent TLSV1_UNRECOGNIZED_NAME errors
                    # This is crucial when connecting to IP addresses instead of hostnames
                    if not self._ssl_verify:
                        connection_kwargs["server_hostname"] = None

                self._ws = connect(self._url, **connection_kwargs)
            except Exception as e:
                if "CERTIFICATE_VERIFY_FAILED" in str(e.args):
                    self._error = "certificate_verify_failed"

                if "The plain HTTP request was sent to HTTPS port" in str(e.args):
                    self._error = "http_used"

                if "TLSV1_UNRECOGNIZED_NAME" in str(e.args):
                    self._error = "tlsv1_not_supported"

                if "No WebSocket UPGRADE" in str(e.args):
                    self._error = "websocket_not_supported"

                if "No address associated with hostname" in e.args:
                    self._error = "unknown_hostname"

                if "Connection refused" in e.args:
                    self._error = "connection_refused"

                if "No route to host" in e.args or "Name or service not known" in str(
                    e
                ):
                    self._error = "invalid_hostname"

                if "timed out while waiting for handshake response" in e.args or "timed out" in str(e).lower():
                    self._error = "handshake_timeout"

                if "404" in str(e):
                    self._error = "api_not_found"

                # Set a default error if none of the specific errors matched
                if not self._error:
                    self._error = "connection_refused"

                if not self._error_logged:
                    _LOGGER.error("TrueNAS %s failed to connect (%s)", self._host, e)

                self._error_logged = True
                return False

            try:
                # Authenticate using auth.login_with_api_key (v25.10.2 API)
                payload = {
                    "method": "auth.login_with_api_key",
                    "jsonrpc": "2.0",
                    "id": 0,
                    "params": [self._api_key],
                }
                self._ws.send(json.dumps(payload))
                message = self._ws.recv()
                data = json.loads(message)
                self._connected = data["result"]
                if not self._connected:
                    self._error = "invalid_key"

            except Exception as e:
                if not self._error_logged:
                    _LOGGER.error("TrueNAS %s failed to login (%s)", self._host, e)

                self._error_logged = True
                return False

            self._error_logged = False
            return self._connected

    # ---------------------------
    #   disconnect
    # ---------------------------
    def disconnect(self) -> bool:
        """Close WebSocket connection.
        
        Returns:
            bool: Always returns False (disconnected state)
        """
        if hasattr(self, "_ws") and self._ws:
            self._ws.close()

        self._connected = False
        return self._connected

    # ---------------------------
    #   reconnect
    # ---------------------------
    def reconnect(self) -> bool:
        """Disconnect and reconnect to TrueNAS.
        
        Returns:
            bool: Connection state after reconnection attempt
        """
        self.disconnect()
        self.connect()
        return self._connected

    # ---------------------------
    #   connected
    # ---------------------------
    def connected(self) -> bool:
        """Check if currently connected to TrueNAS.
        
        Returns:
            bool: Current connection state
        """
        return self._connected

    # ---------------------------
    #   connection_test
    # ---------------------------
    def connection_test(self) -> tuple:
        """Test the connection by connecting and querying system.info.
        
        Returns:
            tuple: (connected: bool, error: str)
        """
        self.connect()
        if self.connected():
            self.query("system.info")

        return self._connected, self._error

    # ---------------------------
    #   stream
    # ---------------------------
    def stream(
        self, name: str, *, limit: int, idle: float = 1.0, timeout: float = 10.0
    ) -> list:
        """Subscribe to an event source and return what it sends.

        Uses its own connection, so events never mix with query replies. Stops
        after limit events, a quiet spell following the first one, or timeout.
        Raises OSError or RuntimeError when TrueNAS refuses or can't be reached.
        """
        if self._use_ssl and self._ssl_context is None:
            self._ssl_context = self._build_ssl_context()

        kwargs = {"max_size": 16777216, "open_timeout": 10}
        if self._use_ssl:
            kwargs["ssl"] = self._ssl_context
            if not self._ssl_verify:
                kwargs["server_hostname"] = None

        events: list = []
        try:
            with connect(self._url, **kwargs) as socket:

                def send(msg_id: int, method: str, params: list) -> None:
                    socket.send(
                        json.dumps(
                            {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params}
                        )
                    )

                send(0, "auth.login_with_api_key", [self._api_key])
                if not json.loads(socket.recv(timeout=10)).get("result"):
                    raise RuntimeError("TrueNAS refused the API key")
                send(1, "core.subscribe", [name])

                end = monotonic() + timeout
                while len(events) < limit and (left := end - monotonic()) > 0:
                    try:
                        data = json.loads(
                            socket.recv(timeout=min(left, idle) if events else left)
                        )
                    except TimeoutError:
                        break
                    params = data.get("params") or {}
                    error = data.get("error") or params.get("error")
                    if error:
                        reason = (error.get("data") or error).get("reason")
                        raise RuntimeError(reason or "TrueNAS refused the request")
                    if data.get("method") == "collection_update":
                        events.append(params.get("fields"))
        except (RuntimeError, OSError):
            raise
        except Exception as err:
            raise RuntimeError(str(err)) from err
        return events

    # ---------------------------
    #   query
    # ---------------------------
    def query(self, service: str, params: dict[str, Any] | None = {}) -> list | None:
        """Execute an API query using JSON-RPC 2.0.
        
        This method sends a JSON-RPC 2.0 request to the TrueNAS API. The request format is:
        {
            "method": "<service>",
            "jsonrpc": "2.0",
            "id": 0,
            "params": [<params>]
        }
        
        Common TrueNAS v25.10.2 API methods:
        - system.info: Get system information
        - interface.query: Get network interfaces
        - disk.query: Get disks
        - pool.query: Get storage pools
        - pool.dataset.query: Get datasets
        - virt.instance.query: Get virtual machines
        - app.query: Get applications
        - service.query: Get services
        - cloudsync.query: Get cloud sync tasks
        - replication.query: Get replication tasks
        - pool.snapshottask.query: Get snapshot tasks
        - update.status: Check for updates
        - reporting.netdata_get_data: Get metrics
        
        Args:
            service: The API method name (e.g., "system.info")
            params: Parameters for the method (optional)
        
        Returns:
            The result data from the API, or None if query failed
        """
        if not self.connected():
            self.connect()

        with self.lock:
            self._error = ""
            try:
                _LOGGER.debug(
                    "TrueNAS %s query: %s, %s",
                    self._host,
                    service,
                    params,
                )
                payload = {
                    "method": service,
                    "jsonrpc": "2.0",
                    "id": 0,
                    "params": [],
                }
                if params != {}:
                    if type(params) is not list:
                        params = [params]
                    payload["params"] = params

                self._ws.send(json.dumps(payload))
                message = self._ws.recv()
                if message.startswith("{"):
                    data = json.loads(message)
                    if "result" in data:
                        data = data["result"]
                    else:
                        self._error = "malformed_result"

                    if type(data) is dict and data.get("error"):
                        if (
                            "data" in data["error"]
                            and "reason" in data["error"]["data"]
                        ):
                            _LOGGER.error(
                                "TrueNAS %s query (%s) error: %s",
                                self._host,
                                service,
                                data["error"]["data"]["reason"],
                            )
                        else:
                            _LOGGER.error(
                                "TrueNAS %s query (%s) error: %s",
                                self._host,
                                service,
                                data["error"]["message"],
                            )
                else:
                    data = message

                _LOGGER.debug(
                    "TrueNAS %s query (%s) response: %s", self._host, service, data
                )
            except Exception as e:
                _LOGGER.warning(
                    'TrueNAS %s unable to fetch data "%s" (%s)',
                    self._host,
                    service,
                    e,
                )
                self.disconnect()
                self._error = str(e)
                return None

            return data

    @property
    def error(self):
        """Get the last error message.
        
        Returns:
            str: Last error message or empty string
        """
        return self._error
