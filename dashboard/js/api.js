async function get(path) {
  const response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(8000) })
  if (!response.ok) throw new Error(`Error HTTP ${response.status}`)
  return response.json()
}

export function readingsUrl(id, start, end) {
  const params = new URLSearchParams({ station: id, from: start, to: end })
  return `/readings?${params}`
}

async function loadSeries(station, last, interval) {
  // Reservamos cada posición por secuencia para no tapar las pérdidas del sensor
  station.samples = []
  if (last < 0) return
  const records = await get(readingsUrl(station.station_id, 0, last * interval))
  let i = 0
  while (i < records.length) {
    const record = records[i]
    station.samples[record.reading.seq] = record
    i++
  }
}

export async function load(previousTip) {
  const status = await get("/status")
  if (status.tip === previousTip) return null

  // El génesis indica cuánto dura cada muestra y cada ventana
  const [headers, stations] = await Promise.all([get("/chain/headers?from=0"), get("/stations")])
  if (headers.at(-1).block_hash !== status.tip) return null
  const timing = headers[0].header.nominal_params.time
  const interval = timing.sample_interval_minutes * 60
  const duration = timing.duration_hours * 3600
  const blocks = Math.ceil(duration / (interval * timing.samples_per_block))
  const end = status.height === 0 ? 0 : headers[status.height].header.window_end
  const last = Math.ceil(end / interval) - 1

  const queries = []
  let i = 0
  while (i < stations.length) {
    queries.push(loadSeries(stations[i], last, interval))
    i++
  }
  await Promise.all(queries)

  // Una reorganización puede cambiar incluso las marcas de lecturas anteriores
  const check = await get("/status")
  if (status.tip !== check.tip) return null
  return { status, stations, interval, last, blocks, genesis: headers[0].block_hash }
}
