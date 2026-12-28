import assert from "node:assert/strict"
import { test } from "node:test"
import { hour, level, state } from "../../../dashboard/js/river.js"
import { load, readingsUrl } from "../../../dashboard/js/api.js"

test("El límite de pH es estricto y los de los metales son inclusivos", () => {
  const reading = { ph: 6.5, mn: 0.499, cu: 0.099 }
  assert.equal(level({ reading }), "normal")
  reading.ph = 5.5
  assert.equal(level({ reading }), "warning")
  reading.ph = 5.49
  assert.equal(level({ reading }), "critical")

  reading.ph = 7
  reading.mn = 0.5
  assert.equal(level({ reading }), "warning")
  reading.mn = 2
  assert.equal(level({ reading }), "critical")
  reading.mn = 0
  reading.cu = 0.1
  assert.equal(level({ reading }), "warning")
  reading.cu = 0.35
  assert.equal(level({ reading }), "critical")
})

test("FLAGGED conserva el nivel medido y una pérdida queda sin datos", () => {
  const record = { status: "FLAGGED", reading: { ph: 6, mn: 2, cu: 0.05 } }
  assert.equal(state(record), "flagged")
  assert.equal(level(record), "critical")
  assert.equal(state(undefined), "missing")
})

test("La consulta mantiene los huecos incluso si se pierde la última muestra", async context => {
  const time = { sample_interval_minutes: 5, duration_hours: 1, samples_per_block: 12 }
  const status = { height: 1, tip: "bloque1" }
  const responses = {
    "/status": status,
    "/stations": [{ station_id: "S5" }],
    "/chain/headers?from=0": [
      { block_hash: "inicio", header: { nominal_params: { time } } },
      { block_hash: "bloque1", header: { window_end: 3600 } }
    ],
    "/readings?station=S5&from=0&to=3300": [{ reading: { seq: 0 } }, { reading: { seq: 2 } }]
  }
  context.mock.method(globalThis, "fetch", async path => Response.json(responses[path]))
  const data = await load()
  assert.equal(data.last, 11)
  assert.equal(hour(data.last * data.interval), "00:55")
  assert.equal(data.stations[0].samples[1], undefined)
  assert.equal(data.stations[0].samples[2].reading.seq, 2)
  assert.equal(data.stations[0].samples[11], undefined)
  assert.equal(await load("bloque1"), null)
  assert.equal(readingsUrl("S5", 300, 600), "/readings?station=S5&from=300&to=600")
})

test("Con solo el génesis todavía no se solicitan lecturas", async context => {
  const time = { sample_interval_minutes: 5, duration_hours: 24, samples_per_block: 12 }
  const responses = {
    "/status": { height: 0, tip: "inicio" },
    "/stations": [{ station_id: "S5" }],
    "/chain/headers?from=0": [{ block_hash: "inicio", header: { nominal_params: { time } } }]
  }
  context.mock.method(globalThis, "fetch", async path => {
    assert.ok(path in responses, path)
    return Response.json(responses[path])
  })
  const data = await load()
  assert.equal(data.last, -1)
  assert.equal(data.blocks, 24)
  assert.deepEqual(data.stations[0].samples, [])
})

test("Si el último hash cambia durante la descarga se descartan las series mezcladas", async context => {
  const time = { sample_interval_minutes: 5, duration_hours: 1, samples_per_block: 12 }
  const responses = {
    "/status": { height: 1, tip: "primero" },
    "/stations": [{ station_id: "S5" }],
    "/chain/headers?from=0": [
      { block_hash: "inicio", header: { nominal_params: { time } } },
      { block_hash: "primero", header: { window_end: 3600 } }
    ]
  }
  context.mock.method(globalThis, "fetch", async path => {
    if (path.startsWith("/readings?")) {
      // La altura sigue siendo la misma tras el desempate
      responses["/status"].tip = "segundo"
      return Response.json([{ reading: { seq: 0 } }])
    }
    return Response.json(responses[path])
  })
  assert.equal(await load(), null)
  assert.equal(responses["/status"].tip, "segundo")
})
