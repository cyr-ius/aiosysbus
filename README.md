# aiosysbus

Manage your Livebox in Python

Easily manage your Livebox in Python.
Check your config, configure your dhcp, disable your wifi, monitor your LAN activity and many others, on LAN or remotely.

aiosysbus is a python library implementing fir the Livebox v3.

This project is based on stilllman/aiofreepybox, which provides the same features as aiofreepybox in a synchronous manner.

## WARNING

**Version 1.0.0 and above** makes all these calls asynchronously.
It breaks the compatibility of previous codes

## Install

Use the PIP package manager

```bash
$ pip install aiosysbus
```

Or manually download and install the last version from github

```bash
$ git clone https://github.com/cyr-ius/aiosysbus.git
$ python setup.py install
```

## Get started

aiosysbus < 1.0.0

```python
# Import the aiosysbus package.
from aiosysbus import AIOSysbus

async def reboot()
    # Instantiate the Sysbus class using default options.
    lvbx = AIOSysbus('192.168.1.1','80','xxxxxx')

    # Connect to the livebox with default options.
    lvbx.connect()

    # Do something useful, rebooting your livebox for example.
    lvbx.system.reboot()

    # Properly close the session.
    lvbx.close()
```

aiosysbus >= 1.0.0

```python
import asyncio
import logging


async def async_main() -> None:
    # Instantiate the Sysbus class using default options.
    api = AIOSysbus(username=xxxx, password=xxxx, host=HOST)
    # Connect to the livebox.
    await api.async_connect()
    # Query example
    parameters = {"parameters": {"expression": {"wifi": "wifi && .Active==False"}}}
    devices = await api.devices.async_get_devices(parameters)

    # Release the session, the Livebox accepts a limited number of them.
    await api.async_logout()
    await api.async_close()


if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(async_main())
```

A session left open by a crash stays allocated on the Livebox until it
expires. Save `api.session_state` (context ID and cookies, `None` when no
session is open) and release it at the next start:

```python
saved = api.session_state  # store it, e.g. as JSON

# Next run, before opening a new session:
await api.async_release_session(saved)
```

### Events

`api.event_channel` receives the events pushed by the Livebox (HTTP long
polling), in the same session as the API calls:

```python
def on_event(event: dict) -> None:
    print(event)


api.event_channel.register_callback(on_event)
# Runs until the task is cancelled or an error is raised.
await api.event_channel.async_listen(["Devices.Device"])
```

Use `api.event_channel.async_poll()` to send a single request.

Have a look at the [example.py](https://github.com/cyr-ius/aiosysbus/blob/master/example.py) for a more complete overview.

## Notes on HTTPS

The connection uses HTTP by default: the password and the session token are sent
in clear text. Use HTTPS outside your local network, if your Livebox can be
reached this way:

```python
api = AIOSysbus(username=xxxx, password=xxxx, host=HOST, port=443, use_tls=True)
```

Set `port` too, it stays at 80 otherwise. The certificate is verified by default.
`verify_tls=False` accepts any certificate, such as a self-signed one, but no
longer protects against someone impersonating the Livebox: keep it for a network
you trust.
