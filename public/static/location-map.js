import "./vendor/leaflet-1.9.4/leaflet.js";

// Called only after the user explicitly requests map tiles.
export function showLocationMap(container, current, onSelect, onError) {
  const L = window.L;
  const coverage = L.latLngBounds([16, 108.1], [16.12, 108.3]);
  const start = current && coverage.contains(current) ? current : null;
  const propertyZoom = 17;
  const map = L.map(container, {
    minZoom: 12, maxZoom: 19, maxBounds: coverage, maxBoundsViscosity: 1,
    doubleClickZoom: false, zoomControl: false, attributionControl: false
  }).setView(start || [16.0544, 108.2022], start ? propertyZoom : 13);
  L.control.zoom({
    zoomInTitle: container.dataset.zoomIn,
    zoomOutTitle: container.dataset.zoomOut
  }).addTo(map);
  L.control.attribution({ prefix: false }).addTo(map);
  const credit = document.createElement("a");
  credit.href = "https://www.openstreetmap.org/copyright";
  credit.target = "_blank";
  credit.rel = "noopener noreferrer";
  credit.textContent = container.dataset.contributors;
  const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: `&copy; ${credit.outerHTML}`,
    referrerPolicy: "origin", crossOrigin: "anonymous", maxZoom: 19
  });
  let failed = false;
  tiles.on("tileerror", () => {
    failed = true;
    onError(true);
  });
  tiles.on("loading", () => {
    failed = false;
    onError(false);
  });
  tiles.addTo(map);

  const pin = L.marker(map.getCenter(), {
    interactive: false, keyboard: false,
    icon: L.divIcon({ className: "picker-pin", iconSize: [26, 26], iconAnchor: [13, 31] })
  });
  const hint = document.getElementById("pickerHint");
  function updateHint() {
    const selected = map.hasLayer(pin);
    const message = selected ? hint.dataset.check
      : map.getZoom() >= propertyZoom ? hint.dataset.place : hint.dataset.zoom;
    hint.classList.toggle("is-checking", selected);
    if (hint.textContent !== message) hint.textContent = message;
  }
  map.on("zoomend", updateHint);
  pin.on("add remove", updateHint);
  updateHint();

  function select(point) {
    if (failed) return;
    if (!coverage.contains(point)) {
      pin.remove();
      onSelect(null);
      return;
    }
    pin.setLatLng(point).addTo(map);
    onSelect(point);
  }
  if (start) select(start);
  map.on("click", ({ latlng }) => select(latlng));
  map.on("keypress", ({ originalEvent }) => {
    if (originalEvent.key === "Enter" && originalEvent.target === container) select(map.getCenter());
  });
  container.focus({ preventScroll: true });
  return () => {
    tiles.off("tileerror loading");
    map.remove();
  };
}
