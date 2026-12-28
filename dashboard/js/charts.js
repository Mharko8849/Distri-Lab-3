import { hour, indicators } from "./river.js"

export function buildCharts() {
  let i = 0
  while (i < indicators.length) {
    const field = indicators[i]
    const card = document.createElement("article")
    card.style.setProperty("--line", field.color)
    card.innerHTML = `
      <div class="value"><h3>${field.name}</h3><b>—</b><small>${field.unit}</small></div>
      <svg class="chart" role="img"></svg>
      <div class="tip" hidden></div>`
    document.querySelector("#charts").append(card)

    const sign = field.key === "ph" ? "&lt;" : "≥"
    const row = document.createElement("tr")
    const label = field.unit ? `${field.name.split(" ")[0]} (${field.unit})` : field.name
    row.innerHTML = `<td>${label}</td>
      <td>${sign} ${field.warning.toLocaleString("es-CL")}</td>
      <td>${sign} ${field.critical.toLocaleString("es-CL")}</td>`
    document.querySelector("#thresholds").append(row)
    i++
  }
}

function scale(samples, field, start, end) {
  let high = 0
  let low = Infinity
  let i = start
  while (i <= end) {
    if (samples[i]) {
      const value = samples[i].reading[field.key]
      high = Math.max(high, value)
      low = Math.min(low, value)
    }
    i++
  }

  if (low === Infinity) return { bottom: 0, step: 1 }
  const bottom = field.key === "ph" ? Math.max(0, Math.floor(low * 2) / 2 - 0.5) : 0
  const range = Math.max(high - bottom, 0.01)
  const unit = 10 ** Math.floor(Math.log10(range / 4))
  const step = Math.ceil(range / 4 / unit) * unit
  return { bottom, step }
}

function drawChart(card, field, samples, start, end, seq, interval, seek, spacing) {
  const svg = card.querySelector(".chart")
  const tip = card.querySelector(".tip")
  const width = svg.clientWidth
  const left = 42
  const right = width - 17
  const { bottom, step } = scale(samples, field, start, end)
  const count = Math.max(1, end - start)
  const x = i => left + (i - start) * (right - left) / count
  const y = value => 128 - (value - bottom) * 29 / step
  const valueAt = i => samples[i]?.reading[field.key]
  const format = value => value.toFixed(field.digits).replace(".", ",")
  const current = valueAt(seq)
  card.querySelector("b").textContent = current === undefined ? "—" : format(current)
  svg.setAttribute("aria-label", `${field.name} de ${hour(start * interval)} a ${hour(end * interval)}`)
  tip.hidden = true

  let drawing = `<defs><linearGradient id="${field.key}" x2="0" y2="1">
    <stop stop-color="${field.color}" stop-opacity=".21"/>
    <stop offset="1" stop-color="${field.color}" stop-opacity=".015"/>
    </linearGradient></defs>`
  let i = 0
  while (i <= 4) {
    const pos = 128 - i * 29
    const label = Number((bottom + i * step).toFixed(4)).toLocaleString("es-CL", { maximumFractionDigits: 4 })
    drawing += `<path stroke="#29403c" stroke-dasharray="3 4" d="M${left} ${pos}H${right}"/>
      <text text-anchor="end" x="${left - 8}" y="${pos + 4}">${label}</text>`
    i++
  }

  let seconds = Math.ceil(start * interval / spacing) * spacing
  while (seconds <= end * interval) {
    drawing += `<text x="${x(seconds / interval)}" y="151" text-anchor="middle">${hour(seconds)}</text>`
    seconds += spacing
  }

  // Cerramos cada tramo al encontrar una pérdida, sin unir los extremos del hueco
  let points = ""
  let first = start
  let marks = ""
  i = start
  while (i <= end) {
    const value = valueAt(i)
    if (value !== undefined) {
      if (!points) first = i
      const px = x(i)
      const py = y(value)
      points += `${px},${py} `
      if (samples[i].status === "FLAGGED") {
        marks += `<circle cx="${px}" cy="${py}" r="3.5" fill="#cb99ff" stroke="#142320"/>`
      }
      if (i === end || valueAt(i + 1) === undefined) {
        if (first === i) {
          drawing += `<circle cx="${px}" cy="${py}" r="2.5" fill="${field.color}"/>`
        } else {
          drawing += `<polygon points="${x(first)},128 ${points}${px},128" fill="url(#${field.key})"/>
            <polyline points="${points}" stroke="${field.color}" stroke-width="1.6" stroke-linejoin="round" fill="none"/>`
        }
        points = ""
      }
    }
    i++
  }

  if (seq >= start && seq <= end) {
    drawing += `<path d="M${x(seq)} 8V128" stroke="#efca7e" stroke-dasharray="3 3"/>`
    if (current !== undefined) {
      drawing += `<circle cx="${x(seq)}" cy="${y(current)}" r="5" fill="${field.color}" stroke="white" stroke-width="2"/>`
    }
  }
  svg.innerHTML = drawing + marks + '<path class="guide" stroke="#dfebe2" stroke-dasharray="2 2"/>'

  function nearest(event) {
    const pos = event.clientX - svg.getBoundingClientRect().left
    const offset = Math.round((pos - left) * count / (right - left))
    return Math.min(end, Math.max(start, start + offset))
  }

  svg.onclick = event => seek(nearest(event))
  // Compartimos el instante al recorrer cualquiera de las tres curvas
  function preview(index) {
    const guide = svg.querySelector(".guide")
    if (index === null) {
      tip.hidden = true
      guide.removeAttribute("d")
      return
    }
    guide.setAttribute("d", `M${x(index)} 8V128`)
    const value = valueAt(index)
    const text = value === undefined ? "Sin datos" : `${format(value)} ${field.unit}`
    tip.textContent = `${hour(index * interval)} · ${text}`
    tip.hidden = false
    tip.style.left = `${Math.min(svg.offsetLeft + x(index), card.clientWidth - tip.offsetWidth - 4)}px`
  }
  return { nearest, preview }
}

export function drawCharts(samples, start, end, seq, interval, seek) {
  const cards = document.querySelector("#charts").children
  // El gráfico central es el más estrecho, usamos sus marcas de tiempo en los tres
  const width = cards[1].querySelector(".chart").clientWidth - 59
  const minimum = (end - start) * interval * 50 / width
  const steps = [300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600, 43200]
  let stepIndex = 0
  while (stepIndex < steps.length - 1 && steps[stepIndex] < minimum) stepIndex++

  const charts = []
  function previewAll(index) {
    let i = 0
    while (i < charts.length) {
      charts[i].preview(index)
      i++
    }
  }
  let i = 0
  while (i < indicators.length) {
    const chart = drawChart(cards[i], indicators[i], samples, start, end, seq, interval, seek, steps[stepIndex])
    charts.push(chart)
    const svg = cards[i].querySelector(".chart")
    svg.onpointermove = event => previewAll(chart.nearest(event))
    svg.onpointerleave = () => previewAll(null)
    i++
  }
}
