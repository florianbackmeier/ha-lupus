# lupus

Async Python client for the web API of Lupus Electronics XT alarm panels
(XT1 Plus, XT2, XT2 Plus, XT3; XT4 best effort). Built for the
[ha-lupus](https://github.com/florianbackmeier/ha-lupus) Home Assistant integration.

Unaffiliated with Lupus Electronics GmbH. Work in progress: only the transport and the
capture tool exist so far.

```python
async with aiohttp.ClientSession() as session:
    client = LupusClient(session, "192.0.2.10", "user", "password")
    status = await client.get_json("/action/panelCondGet")
```
