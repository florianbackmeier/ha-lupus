# lupus

Async Python client for the web API of Lupus Electronics XT alarm panels
(XT1 Plus, XT2, XT2 Plus, XT3; XT4 best effort). Built for the
[ha-lupus](https://github.com/florianbackmeier/ha-lupus) Home Assistant integration.

Unaffiliated with Lupus Electronics GmbH. Pre-release: the API may change until 1.0.

Writes are covered by tests against `lupus.testing.FakePanel` only. The write requests are
built from the API reference and ioBroker's behaviour, not from a real panel (⚠ VERIFY).

```python
async with aiohttp.ClientSession() as session:
    client = LupusClient(session, "192.0.2.10", "user", "password")
    panel = LupusPanel(client)
    await panel.async_update_fast()  # status and devices
    await panel.async_update_slow()  # forms, logs, cameras

    await panel.async_set_mode(1, ArmMode.ARMED)
    await panel.async_switch("123", True)
    await panel.async_set_level("124", 40)  # debounced, pending state until confirmed
    await panel.async_lock("125", LockAction.UNLOCK)
    await panel.async_shutdown()
```

Never arm, disarm, switch, open a lock or send an SMS on a real panel from a test.
