# Data formats by example

Every message of one sandbox session: a 1v1 Rocket League match where a human plays orange and a **touch tracker** module counts ball touches. msgpack is shown as JSON, and the two frames of an event (envelope, then `payload`) as one object.

The obs, action, engine action and reward formats below are **this env's**. RLGym leaves these types open, so another env can have different shapes, dicts or something else; the `channels` event announces the actual formats.

## 1. What *collect* returns (one step)

```python
Collected(
    agents={
        "blue-0": {"touched": True, "hit_force": 1832.5},
        "orange-0": {"touched": False, "hit_force": 0.0},
    },
    shared={"ball_speed": 2310.7},
)
```

In messages and recordings, `shared` is called `global`:

```json
{
  "agents": {
    "blue-0":   {"touched": true,  "hit_force": 1832.5},
    "orange-0": {"touched": false, "hit_force": 0.0}
  },
  "global": {"ball_speed": 2310.7}
}
```

## 2. `hello`

What an env says once it is ready. This env has no converters.

```json
{
  "v": 0, "kind": "hello", "session": "s-1734", "env": 0, "seq": 0, "time": 1766225000.870,
  "payload": {
    "rlgym_lab": "0.1.0",
    "rlgym_api": "2.0.0",
    "adapter": {"name": "rlgym-lab-rocket-league", "version": "0.1.0"},
    "state_codec": "rocket-league/gamestate@1",
    "agents": ["blue-0", "orange-0"],
    "spaces": {
      "obs":    {"blue-0": ["real", 92], "orange-0": ["real", 92]},
      "action": {"blue-0": ["discrete", 90], "orange-0": ["discrete", 90]}
    },
    "capabilities": ["env.multi_agent", "env.state_codec@1", "env.renderer"],
    "converters": []
  }
}
```

`adapter` and `state_codec` are `null` for an env that has none.

## 3. `channels` event (before the first step, then again whenever a channel appears or its format gets more precise)

```json
{
  "v": 0, "kind": "channels", "session": "s-1734", "env": 0, "seq": 2, "time": 1766225001.020,
  "payload": {
    "core.state":             {"global": {"state": "codec:rocket-league/gamestate@1"}},
    "core.obs":               {"agents": "nd:float32[92]"},
    "core.actions":           {"agents": {"action": "nd:int64[1]", "engine_action": "nd:float32[8]"}},
    "core.rewards":           {"agents": "float64"},
    "core.done":              {"agents": {"terminated": "bool", "truncated": "bool"}},
    "core.reward_components": {"agents": "map<str,float64>"},
    "core.shared_info":       {"global": "map<str,any>"},
    "core.control":           {"agents": "map<str,any>"},
    "touch-tracker": {
      "agents": {"touched": "bool", "hit_force": "float64"},
      "global": {"ball_speed": "float64"}
    }
  }
}
```

`core.control` is listed because a controller (the human player) changed something.

## 4. `episode_start`

```json
{
  "v": 0, "kind": "episode_start", "session": "s-1734", "env": 0, "seq": 1041, "time": 1766225011.400,
  "payload": {
    "run": "r-20261220-01", "episode": 7,
    "started_by": "reset", "continues_from": null,
    "agents": ["blue-0", "orange-0"]
  }
}
```

After a set_state: `"started_by": "set_state"`, `"continues_from": {"episode": 6, "t": 240}`. A `step` with `t = 0` follows, with the initial state and obs.

## 5. `step`

```json
{
  "v": 0, "kind": "step", "session": "s-1734", "env": 0, "seq": 1160, "time": 1766225012.413,
  "payload": {
    "run": "r-20261220-01", "episode": 7, "t": 118,
    "channels": {
      "core.state": {"global": {"state": {"...": "codec output"}}},
      "core.obs": {"agents": {
        "blue-0":   {"nd": "float32", "shape": [92], "data": "<bytes>"},
        "orange-0": {"nd": "float32", "shape": [92], "data": "<bytes>"}}},
      "core.actions": {"agents": {
        "blue-0":   {"action": {"nd": "int64", "shape": [1], "data": "<bytes>"},
                     "engine_action": {"nd": "float32", "shape": [8], "data": "<bytes>"}},
        "orange-0": {"action": null,
                     "engine_action": {"nd": "float32", "shape": [8], "data": "<bytes>"}}}},
      "core.rewards": {"agents": {"blue-0": 0.12, "orange-0": 0.0}},
      "core.done": {"agents": {
        "blue-0":   {"terminated": false, "truncated": false},
        "orange-0": {"terminated": false, "truncated": false}}},
      "core.reward_components": {"agents": {
        "blue-0": {"Touch": 0.1, "Touch/Weight": 0.02},
        "orange-0": {}}},
      "core.shared_info": {"global": {"Metrics": {"Ball/Velocity": 2310.7}}},
      "core.control": {"agents": {
        "orange-0": {"engine_action": {
          "original": null,
          "final": {"nd": "float32", "shape": [8], "data": "<bytes>"},
          "by": ["human-player"]}}}},
      "touch-tracker": {
        "agents": {
          "blue-0":   {"touched": true,  "hit_force": 1832.5},
          "orange-0": {"touched": false, "hit_force": 0.0}},
        "global": {"ball_speed": 2310.7}}
    }
  }
}
```

Orange's policy `action` is `null` because the human player supplied the engine action directly, skipping the action parser for that agent. The recorder saves `payload` as it is.

## 6. `episode_end`, `alert`, `log` and `bye`

```json
{"v": 0, "kind": "episode_end", "session": "s-1734", "env": 0, "seq": 1503, "time": 1766225019.880,
 "payload": {"run": "r-20261220-01", "episode": 7, "reason": "terminated", "length": 342}}
```

```json
{"v": 0, "kind": "alert", "session": "s-1734", "env": 0, "seq": 1161, "time": 1766225012.415,
 "payload": {"run": "r-20261220-01", "episode": 7, "t": 118,
             "observer": "nan-check", "level": "warning",
             "message": "NaN in core.obs for blue-0 (index 41)"}}
```

```json
{"v": 0, "kind": "log", "session": "s-1734", "env": 0, "seq": 1504, "time": 1766225020.310,
 "payload": {"level": "error",
             "message": "the env failed and was paused: ValueError: wrong shape",
             "details": "Traceback (most recent call last):\n  ..."}}
```

`bye` is the last event of an env. After a normal stop, `error` is `null`:

```json
{"v": 0, "kind": "bye", "session": "s-1734", "env": 0, "seq": 0, "time": 1766225020.512,
 "payload": {"error": "the env factory my_bot.env:build_env failed: RuntimeError: no model found"}}
```

## 7. Commands and replies

Two steps, and where the env is after them:

```json
{"v": 0, "kind": "step", "session": "s-1734", "env": 0, "seq": 3, "time": 1766225019.900,
 "payload": {"n": 2}}
```

```json
{"v": 0, "kind": "reply", "session": "s-1734", "env": 0, "seq": 3, "time": 1766225019.931,
 "payload": {"id": 3, "ok": true, "result": {"episode": 8, "t": 2, "running": true, "playing": false}}}
```

Moving CartPole's cart. The engine keeps it inside its limit, so the state in the reply isn't the one that was asked:

```json
{"v": 0, "kind": "set_state", "session": "s-1734", "env": 0, "seq": 4, "time": 1766225020.100,
 "payload": {"patch": {"cart": {"x": 50.0}, "pole": {"theta": 0.1}}}}
```

```json
{"v": 0, "kind": "reply", "session": "s-1734", "env": 0, "seq": 4, "time": 1766225020.104,
 "payload": {"id": 4, "ok": true, "result": {
   "episode": 9, "t": 0, "running": true, "playing": false,
   "state": {"config": {"x_threshold": 2.4, "theta_threshold": 0.20943951023931953},
             "pole": {"mass": 0.1, "length": 0.5, "theta": 0.1, "theta_dot": 0.0},
             "cart": {"mass": 1.0, "x": 2.4, "x_dot": 0.0}}}}}
```

A command that fails:

```json
{"v": 0, "kind": "reply", "session": "s-1734", "env": 0, "seq": 5, "time": 1766225021.310,
 "payload": {"id": 5, "ok": false,
             "error": {"code": "no_actions", "message": "This env has no action function, so it can't step."}}}
```

## 8. Settings of an env process

One line on its stdin. `actions` is `null` without an action function, and `observers` is `null` for the built-in ones. `controllers` are in the order they act, and their `agents` is `null` for all.

```json
{"parent": 18244,
 "address": {"events": "tcp://127.0.0.1:51240", "commands": "tcp://127.0.0.1:51241", "password": "Zk9…"},
 "session": "s-1734", "factory": "my_bot.env:build_env", "actions": "my_bot.env:choose_actions",
 "observers": ["core.state", "core.obs", "touch-tracker"], "env": 0, "run": "r-20261220-01",
 "controllers": [{"id": "human-player", "agents": ["orange-0"]}, {"id": "input-lag", "agents": null}]}
```

`parent` is the process id of the server.

## 9. What *process* publishes

The touch tracker reads `channels["touch-tracker"]`, updates its counts (reset on `episode_start`), and publishes on `plugins/touch-tracker/live`:

```json
{"touches": {"blue-0": 3, "orange-0": 1}, "last_hit_force": {"blue-0": 1832.5}}
```

The returns processor adds up each agent's rewards over the episode. It publishes on `core/returns`, e.g. `{"returns": {"blue-0": 4.81, "orange-0": 0.0}}`, and saves the final values with the episode. It runs here because `core.rewards` is announced as `float64`. When rewards are not one number per agent, it is off and the UI says why; a plugin can summarise other reward types and publish on its own topic.

## 10. WebSocket

```json
{"op": "subscribe", "topic": "plugins/touch-tracker/live", "max_hz": 10}
```

```json
{"topic": "plugins/touch-tracker/live", "session": "s-1734",
 "run": "r-20261220-01", "episode": 7, "t": 118,
 "data": {"touches": {"blue-0": 3, "orange-0": 1}, "last_hit_force": {"blue-0": 1832.5}}}
```

Raw steps for debugging views, filtered to the channels needed:

```json
{"op": "subscribe", "topic": "session/s-1734/steps", "max_hz": 5,
 "fields": ["channels.core.rewards", "channels.touch-tracker"]}
```

## 11. REST

- `GET /plugins/touch-tracker/episodes/7`: the tracker's full per-step results.
- `GET /episodes/7/steps?from=100&to=140&fields=channels.core.state`: recorded records.

In replay, the server feeds recorded records through the same *process* code and the same topic publishes, so a panel doesn't need to know the mode.
