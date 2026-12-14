/* 活動地圖：OpenFreeMap 向量底圖（MapLibre）經 maplibre-gl-leaflet 掛進 Leaflet，
   圖釘依大類換顏色與圖示，popup 內容取自 [data-pt] 隱藏區塊。 */
(function () {
    var el = document.getElementById('ev-map');
    var dataEl = document.getElementById('ev-map-data');
    if (!el || !dataEl || !window.L) return;

    var points = JSON.parse(dataEl.textContent);
    var map = L.map(el, {worldCopyJump: true}).setView([20, 0], 2);

    var attribution = '<a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> ' +
        '&copy; <a href="https://www.openmaptiles.org/" target="_blank" rel="noopener">OpenMapTiles</a> ' +
        'Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
    if (L.maplibreGL && window.maplibregl) {
        L.maplibreGL({style: el.dataset.style, attribution: attribution}).addTo(map);
    }

    function pin(p) {
        var cls = 'ev-pin ev-pin--' + p.type + (p.approx ? ' ev-pin--approx' : '');
        var count = p.n > 1 ? '<b class="ev-pin-count">' + p.n + '</b>' : '';
        return L.divIcon({
            className: 'ev-pin-wrap',
            html: '<span class="' + cls + '"><i class="' + p.icon + '" aria-hidden="true"></i></span>' + count,
            iconSize: [34, 42],
            iconAnchor: [17, 40],
            popupAnchor: [0, -36]
        });
    }

    // 「我的位置」：使用者按了才向瀏覽器請求定位，座標只在這個頁面的 JS 裡用來移動地圖，
    // 不送到伺服器、不存 cookie／localStorage、不進網址。
    var here = null;
    var note = null;
    function showNote(text) {
        if (!note) {
            note = L.DomUtil.create('div', 'ev-map-note', el);
            note.setAttribute('role', 'status');
        }
        note.textContent = text;
        note.hidden = false;
        clearTimeout(showNote.timer);
        showNote.timer = setTimeout(function () { note.hidden = true; }, 5000);
    }
    if (navigator.geolocation) {
        var Locate = L.Control.extend({
            options: {position: 'topleft'},
            onAdd: function () {
                var bar = L.DomUtil.create('div', 'leaflet-bar');
                var a = L.DomUtil.create('a', 'ev-locate', bar);
                a.href = '#';
                a.setAttribute('role', 'button');
                a.title = a.ariaLabel = el.dataset.locate || 'My location';
                a.innerHTML = '<i class="fa-solid fa-location-crosshairs" aria-hidden="true"></i>';
                L.DomEvent.disableClickPropagation(bar);
                L.DomEvent.on(a, 'click', function (e) {
                    L.DomEvent.preventDefault(e);
                    a.classList.add('is-busy');
                    navigator.geolocation.getCurrentPosition(function (pos) {
                        a.classList.remove('is-busy');
                        var ll = [pos.coords.latitude, pos.coords.longitude];
                        if (here) map.removeLayer(here);
                        here = L.marker(ll, {
                            interactive: false,
                            icon: L.divIcon({className: 'ev-here-wrap', html: '<span class="ev-here"></span>', iconSize: [18, 18]})
                        }).addTo(map);
                        map.flyTo(ll, Math.max(map.getZoom(), 8));
                    }, function () {
                        a.classList.remove('is-busy');
                        showNote(el.dataset.locateError || '');
                    }, {enableHighAccuracy: false, timeout: 10000, maximumAge: 60000});
                });
                return bar;
            }
        });
        map.addControl(new Locate());
    }

    var bounds = [];
    points.forEach(function (p) {
        var src = document.querySelector('[data-pt="' + p.id + '"]');
        var ll = [p.lat, p.lng];
        bounds.push(ll);
        var marker = L.marker(ll, {icon: pin(p), riseOnHover: true}).addTo(map);
        if (src) marker.bindPopup(src.cloneNode(true), {maxWidth: 320, className: 'ev-map-popup'});
    });

    if (bounds.length === 1) {
        map.setView(bounds[0], points[0].approx ? 5 : 11);
    } else if (bounds.length > 1) {
        map.fitBounds(bounds, {padding: [40, 40], maxZoom: 10});
    }
})();
