export const indicators = [
  { key: "ph", name: "pH", unit: "", color: "#58cce1", digits: 2, warning: 6.5, critical: 5.5 },
  { key: "mn", name: "Manganeso (Mn)", unit: "mg/L", color: "#62d5ad", digits: 3, warning: 0.5, critical: 2 },
  { key: "cu", name: "Cobre (Cu)", unit: "mg/L", color: "#f4a375", digits: 3, warning: 0.1, critical: 0.35 }
]

export const labels = {
  normal: "Normal", warning: "Advertencia", critical: "Crítico", flagged: "FLAGGED", missing: "Sin datos"
}

const colors = {
  normal: "#5ee1ab", warning: "#ffc254", critical: "#ff7161", flagged: "#cb99ff", missing: "#869797"
}

export function level(record) {
  if (!record) return "missing"

  let result = "normal"
  let i = 0
  while (i < indicators.length) {
    const field = indicators[i]
    const value = record.reading[field.key]
    if (field.key === "ph") {
      if (value < field.critical) return "critical"
      if (value < field.warning) result = "warning"
    } else {
      if (value >= field.critical) return "critical"
      if (value >= field.warning) result = "warning"
    }
    i++
  }
  return result
}

export function state(record) {
  if (record?.status === "FLAGGED") return "flagged"
  return level(record)
}

export function hour(seconds) {
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`
}

// Es el mismo cauce que dibujamos en el relieve de 1440 por 400
function bank(x) {
  return 210 + 43 * Math.sin(x / 82 - 1.3) + 23 * Math.sin(x / 46 + 0.6) + 9 * Math.cos(x / 23 - 1)
}

export function drawRiver() {
  let path = "M0 " + bank(0)
  let x = 2
  while (x <= 1440) {
    path += ` L${x} ${bank(x)}`
    x += 2
  }
  document.querySelector("#course").setAttribute("d", path)

  const legend = document.querySelector(".legend").children
  let i = 0
  while (i < legend.length) {
    const key = legend[i].className
    legend[i].style.setProperty("--dot", colors[key])
    i++
  }
}

export function buildMap(stations, select) {
  const river = document.querySelector("#river")
  const pins = document.querySelector("#stations")
  const pulse = document.querySelector("#pulse")
  const menu = document.querySelector("#station")
  pins.replaceChildren()
  pulse.replaceChildren()
  menu.replaceChildren()
  menu.disabled = false

  const length = stations.at(-1).position_km
  let width = 960
  let i = 0
  while (i < stations.length) {
    const station = stations[i]
    const x = length ? 78 + 1284 * station.position_km / length : 720
    const down = i % 2 === 1
    const pin = document.createElement("button")
    pin.className = down ? "pin down" : "pin"
    pin.style.left = `${x / 14.4}%`
    pin.style.top = `${bank(x) / 4}%`
    pin.innerHTML = "<span><b></b> <small></small></span>"
    pin.querySelector("b").textContent = station.station_id
    pin.querySelector("small").textContent = `${station.position_km} km`
    const index = i
    pin.onclick = () => select(index)
    pins.append(pin)
    menu.add(new Option(`Estación ${station.station_id}`, i))

    const stop = document.createElementNS("http://www.w3.org/2000/svg", "stop")
    stop.setAttribute("offset", x / 1440)
    pulse.append(stop)

    // Dejamos espacio para las etiquetas de la misma orilla en escenarios grandes
    if (i >= 2) {
      const distance = station.position_km - stations[i - 2].position_km
      width = Math.max(width, 110 * length / distance)
    }
    i++
  }
  river.style.minWidth = `${width}px`
}

export function updateMap(stations, selected, seq) {
  const pins = document.querySelector("#stations").children
  const stops = document.querySelector("#pulse").children
  let i = 0
  while (i < stations.length) {
    const station = stations[i]
    const category = state(station.samples[seq])
    const pin = pins[i]
    pin.style.setProperty("--dot", colors[category])
    pin.setAttribute("aria-pressed", i === selected)
    pin.title = `${station.station_id} · ${station.position_km} km · ${labels[category]}`
    pin.setAttribute("aria-label", pin.title)

    // El color entre sensores es ilustrativo, solo pintamos alertas sin marcas de validación
    const alert = category === "critical" || category === "warning"
    stops[i].setAttribute("stop-color", alert ? colors[category] : "#38c7c0")
    stops[i].setAttribute("stop-opacity", alert ? 0.8 : 0)
    i++
  }
  document.querySelector("#level").style.setProperty("--dot", colors[state(stations[selected].samples[seq])])
}

// Cada píxel de la fila guarda el estado de una muestra, incluidos los huecos
export function buildHistory(data, select, seek) {
  const matrix = document.querySelector("#matrix")
  const tip = document.querySelector("#cell")
  matrix.replaceChildren()
  tip.hidden = true
  let i = 0
  while (i < data.stations.length) {
    const index = i
    const station = data.stations[i]
    const row = document.createElement("button")
    row.textContent = station.station_id
    const strip = document.createElement("canvas")
    strip.width = data.last + 1
    strip.height = 1
    const ctx = strip.getContext("2d")
    let j = 0
    while (j <= data.last) {
      ctx.fillStyle = colors[state(station.samples[j])]
      ctx.fillRect(j, 0, 1, 1)
      j++
    }
    row.append(strip)
    row.onclick = event => {
      select(index)
      if (event.target === strip && data.last >= 0) seek(column(event))
    }
    function column(event) {
      const offset = Math.floor(event.offsetX * strip.width / strip.clientWidth)
      return Math.max(0, Math.min(data.last, offset))
    }
    strip.onpointermove = event => {
      if (data.last < 0) return
      const seq = column(event)
      tip.textContent = `${station.station_id} · ${hour(seq * data.interval)} · ${labels[state(station.samples[seq])]}`
      tip.hidden = false
      tip.style.top = `${matrix.offsetTop + row.offsetTop - tip.offsetHeight - 3}px`
      tip.style.left = `${Math.min(event.offsetX, matrix.clientWidth - tip.offsetWidth)}px`
    }
    strip.onpointerleave = () => { tip.hidden = true }
    matrix.append(row)
    i++
  }
  document.querySelector("#axis").innerHTML = document.querySelector("#ticks").innerHTML
}

export function updateHistory(selected, seq, last) {
  const matrix = document.querySelector("#matrix")
  matrix.style.setProperty("--cursor", last < 0 ? "-10%" : `${100 * (seq + 0.5) / (last + 1)}%`)
  let i = 0
  while (i < matrix.children.length) {
    matrix.children[i].setAttribute("aria-pressed", i === selected)
    i++
  }
}
