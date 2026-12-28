import { load, readingsUrl } from "./api.js"
import { buildHistory, buildMap, drawRiver, hour, labels, level, state, updateHistory, updateMap } from "./river.js"
import { buildCharts, drawCharts } from "./charts.js"

const byId = id => document.getElementById(id)
const timeline = byId("timeline")
const play = byId("play")
const historyView = byId("history")
const scroll = document.querySelector(".map-scroll")
const periods = document.querySelector(".period").children
const classes = { mining: "Minera", citizen: "Ciudadana", institutional: "Institucional" }

let data
let selected = 0
let seq = 0
let hours = 0
let follow = true
let timer = null
let loading = false

function select(index) {
  selected = index
  byId("station").value = index
  render()
  centerStation()
}

function centerStation() {
  if (!data || scroll.hidden) return
  const pin = byId("stations").children[selected]
  scroll.scrollLeft = pin.offsetLeft - scroll.clientWidth / 2
}

function showHistory(active) {
  scroll.hidden = active
  historyView.hidden = !active
  byId("heat").setAttribute("aria-pressed", active)
  byId("map").setAttribute("aria-pressed", !active)
  centerStation()
  render()
}

function pause() {
  clearInterval(timer)
  timer = null
  play.title = "Reproducir"
  play.setAttribute("aria-label", play.title)
  play.querySelector("path").setAttribute("d", "M7 4v16l13-8Z")
}

function seek(index) {
  if (data.last < 0) return
  pause()
  follow = index === data.last
  seq = index
  render()
}

function togglePlayback() {
  if (timer !== null) {
    pause()
    return
  }

  follow = false
  if (seq >= data.last) seq = 0
  render()
  play.title = "Pausar"
  play.setAttribute("aria-label", play.title)
  play.querySelector("path").setAttribute("d", "M6 5h4v14H6ZM14 5h4v14h-4Z")
  timer = setInterval(() => {
    seq++
    if (seq >= data.last) {
      follow = true
      pause()
    }
    render()
  }, 150)
}

function updateTimeline() {
  timeline.max = Math.max(1, data.last)
  timeline.disabled = data.last < 1
  play.disabled = timeline.disabled
  byId("latest").disabled = timeline.disabled
  const ticks = byId("ticks")
  ticks.replaceChildren()
  const divisions = Math.min(6, data.last)
  let i = 0
  while (i <= divisions) {
    const tick = document.createElement("span")
    const index = Math.min(data.last, Math.round(i * (data.last + 1) / Math.max(1, divisions)))
    tick.textContent = hour(index * data.interval)
    ticks.append(tick)
    i++
  }
}

function render() {
  if (!data) return
  const station = data.stations[selected]
  const record = station.samples[seq]
  const time = data.last < 0 ? "--:--" : hour(seq * data.interval)
  timeline.value = seq
  timeline.style.setProperty("--progress", `${100 * seq / timeline.max}%`)
  timeline.setAttribute("aria-valuetext", time)
  byId("time").textContent = time
  if (!historyView.hidden) updateHistory(selected, seq, data.last)
  updateMap(data.stations, selected, seq)
  byId("location").textContent = `${classes[station.sensor_class]} · ${station.position_km} km`
  byId("level").className = `badge ${state(record)}`
  byId("level").textContent = labels[state(record)]

  // Al pedir un intervalo corto seguimos al cursor hasta llegar al final de la serie
  const limit = Math.max(0, data.last)
  const span = hours ? Math.round(hours * 3600 / data.interval) : limit
  const start = Math.max(0, Math.min(seq - Math.floor(span / 2), limit - span))
  const end = Math.min(limit, start + span)
  drawCharts(station.samples, start, end, seq, data.interval, seek)
  const csv = byId("csv")
  if (data.last >= 0) {
    csv.href = readingsUrl(station.station_id, start * data.interval, end * data.interval) + "&format=csv"
  } else {
    csv.removeAttribute("href")
  }

  const proof = byId("proof")
  proof.hidden = !record
  if (!record) {
    byId("reading").textContent = data.last < 0 ? "Esperando el primer bloque" : `Sin muestra confirmada a las ${time}`
    proof.removeAttribute("href")
    return
  }

  let text = `Lectura ${record.reading_id} · Bloque ${record.block_height} · ${time}`
  if (record.status === "FLAGGED") {
    text += ` · Nivel: ${labels[level(record)]} · ${record.rules.join(", ")}`
    if (record.retroactive) text += ` · Marca retroactiva en el bloque ${record.flag_block_height}`
  }
  byId("reading").textContent = text
  proof.href = `/proof/${encodeURIComponent(record.reading_id)}`
  proof.download = `${station.station_id}-${seq}.json`
}

async function refresh() {
  if (loading) return
  loading = true
  byId("refresh").classList.add("busy")
  const notice = byId("notice")
  try {
    const next = await load(data?.status.tip)
    if (next) {
      const reset = next.genesis !== data?.genesis
      data = next
      if (reset) {
        pause()
        follow = true
        buildMap(data.stations, select)
        const distance = data.stations.at(-1).position_km
        byId("coverage").textContent = `${data.stations.length} estaciones · ${distance} km`
        selected = 0
        let i = 0
        while (i < data.stations.length) {
          if (data.stations[i].station_id === "S5") selected = i
          i++
        }
      }
      if (follow || seq > data.last) seq = Math.max(0, data.last)
      updateTimeline()
      buildHistory(data, select, seek)
      if (reset) select(selected)
      else render()
    }
    if (!data) return

    byId("node").className = "normal"
    byId("node").textContent = `Nodo ${data.status.node_id}`
    byId("height").textContent = `Bloque ${data.status.height} / ${data.blocks}`
    notice.className = ""
    notice.hidden = data.last >= 0
    notice.textContent = "Esperando el primer bloque. El mapa y las series se actualizarán al confirmarse las lecturas."
  } catch {
    byId("node").className = "critical"
    byId("node").textContent = "Sin conexión"
    notice.hidden = false
    notice.className = "error"
    notice.textContent = "No se pudo actualizar el panel. Se conservan los últimos datos recibidos y se reintentará automáticamente."
  } finally {
    loading = false
    byId("refresh").classList.remove("busy")
  }
}

byId("map").onclick = () => showHistory(false)
byId("heat").onclick = () => showHistory(true)
byId("limits").onclick = () => byId("dialog").showModal()
byId("refresh").onclick = refresh
byId("latest").onclick = () => seek(data.last)
byId("station").onchange = event => select(Number(event.target.value))
play.onclick = togglePlayback
timeline.oninput = () => seek(timeline.valueAsNumber)
document.querySelector(".period").onclick = event => {
  if (!event.target.matches("button")) return
  hours = Number(event.target.dataset.hours)
  let i = 0
  while (i < periods.length) {
    periods[i].setAttribute("aria-pressed", periods[i] === event.target)
    i++
  }
  render()
}

window.addEventListener("resize", () => {
  render()
  centerStation()
})
drawRiver()
buildCharts()
refresh()
setInterval(refresh, 2000)
