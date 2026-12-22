import QtQuick
import QtQuick.Shapes

// Stylised top-down Glorious Model D Wireless (front = top, side buttons on the
// left), built the same way as MouseView (G502 X): a normalized outline scaled to
// px, honeycomb palm, side light strips, and one clickable marker per button. The
// SELECTED and HOVERED buttons light up in Theme.accent.
//
// Our own drawing. Proportions from Glorious's published dimensions and review
// photos used only as a reference; no photo pixels are used.
Item {
    id: root
    readonly property real aspect: 0.55             // width/height
    implicitWidth: 260
    implicitHeight: implicitWidth / aspect

    // ---- API (same as MouseView) -------------------------------------------
    property int selectedIndex: -1
    signal buttonActivated(int index, string name)
    // Side light strips: shown unless the lighting is known to be off; drawn in
    // stripColor (the remembered single colour) or the theme accent.
    property bool lightsOn: true
    property color stripColor: Theme.accent

    // Button ids match the mouse's own numbering (GloriousBridge.BUTTON_NAMES).
    readonly property var buttons: [
        { i: 1,  name: "Left Click",  nx: 0.250, ny: 0.180, r: 0.050 },
        { i: 2,  name: "Right Click", nx: 0.720, ny: 0.180, r: 0.050 },
        { i: 3,  name: "Wheel Click", nx: 0.468, ny: 0.140, wheel: true },
        { i: 16, name: "Wheel Up",    nx: 0.468, ny: 0.058, chevron: 1 },
        { i: 17, name: "Wheel Down",  nx: 0.468, ny: 0.228, chevron: -1 },
        { i: 20, name: "DPI Button",  nx: 0.468, ny: 0.315, pill: true },
        { i: 5,  name: "Forward",     nx: 0.030, ny: 0.335, side: true },
        { i: 4,  name: "Back",        nx: 0.030, ny: 0.410, side: true }
    ]
    readonly property var bodyPts: [
        [0.420,0.000],[0.470,0.022],[0.530,0.022],[0.590,0.004],[0.740,0.030],
        [0.880,0.058],[0.925,0.140],[0.940,0.300],[0.955,0.440],[0.985,0.580],
        [0.990,0.640],[0.975,0.740],[0.935,0.810],[0.885,0.860],[0.810,0.912],
        [0.710,0.962],[0.580,0.995],[0.440,0.992],[0.300,0.965],[0.200,0.935],
        [0.130,0.880],[0.085,0.825],[0.055,0.740],[0.040,0.650],[0.025,0.520],
        [0.030,0.300],[0.040,0.120],[0.120,0.035],[0.270,0.010]
    ]
    // Catmull-Rom -> cubic beziers; closed loop or open stroke. Returns an SVG path.
    function smooth(p, w, h, closed) {
        var n = p.length
        function X(i) { return p[closed ? ((i % n) + n) % n : Math.max(0, Math.min(n - 1, i))][0] * w }
        function Y(i) { return p[closed ? ((i % n) + n) % n : Math.max(0, Math.min(n - 1, i))][1] * h }
        var d = "M " + X(0) + "," + Y(0) + " "
        for (var i = 0; i < (closed ? n : n - 1); i++) {
            d += "C " + (X(i) + (X(i + 1) - X(i - 1)) / 6) + "," + (Y(i) + (Y(i + 1) - Y(i - 1)) / 6) + " "
               + (X(i + 1) - (X(i + 2) - X(i)) / 6) + "," + (Y(i + 1) - (Y(i + 2) - Y(i)) / 6) + " "
               + X(i + 1) + "," + Y(i + 1) + " "
        }
        return d + (closed ? "Z" : "")
    }
    // Is a normalized point inside the outline shrunk towards the palm?
    function inside(nx, ny) {
        var p = root.bodyPts, n = p.length, c = false, k = 0.78, ox = 0.5, oy = 0.62
        for (var i = 0, j = n - 1; i < n; j = i++) {
            var xi = ox + (p[i][0] - ox) * k, yi = oy + (p[i][1] - oy) * k
            var xj = ox + (p[j][0] - ox) * k, yj = oy + (p[j][1] - oy) * k
            if (((yi > ny) !== (yj > ny)) && (nx < (xj - xi) * (ny - yi) / (yj - yi) + xi)) c = !c
        }
        return c
    }

    // ----------------------------------------------------------------- body
    Shape {
        anchors.fill: parent; antialiasing: true
        ShapePath {
            strokeColor: "#3C414C"; strokeWidth: 1.4
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: 0; y2: root.height
                GradientStop { position: 0.0;  color: "#2B2F3A" }
                GradientStop { position: 0.55; color: "#1C1F27" }
                GradientStop { position: 1.0;  color: "#101218" }
            }
            PathSvg { path: root.smooth(root.bodyPts, root.width, root.height, true) }
        }
    }
    // honeycomb palm
    Item {
        anchors.fill: parent
        Repeater {
            model: 14 * 12
            delegate: Shape {
                required property int index
                readonly property int row: Math.floor(index / 12)
                readonly property int col: index % 12
                readonly property real s: root.width * 0.082
                readonly property real cx: root.width * (0.03 + col * 0.091 + (row % 2) * 0.0455)
                readonly property real cy: root.height * 0.515 + row * s * 0.86
                visible: cy / root.height > 0.5 && root.inside(cx / root.width, cy / root.height)
                antialiasing: true
                ShapePath {
                    strokeColor: "#262A33"; strokeWidth: 1; fillColor: "#0B0D12"
                    PathPolyline {
                        path: { var p = []; for (var k = 0; k <= 6; k++) { var a = Math.PI / 6 + k * Math.PI / 3;
                                p.push(Qt.point(cx + s * 0.47 * Math.cos(a), cy + s * 0.47 * Math.sin(a))) } return p }
                    }
                }
            }
        }
    }
    // click seams: centre line and the curve where the clicks end
    Shape {
        anchors.fill: parent; antialiasing: true
        ShapePath {
            strokeColor: "#454B57"; strokeWidth: 1; fillColor: "transparent"
            PathSvg { path: root.smooth([[0.468,0.26],[0.468,0.30],[0.468,0.44]], root.width, root.height, false) }
        }
        ShapePath {
            strokeColor: "#454B57"; strokeWidth: 1; fillColor: "transparent"
            PathSvg { path: root.smooth([[0.04,0.45],[0.25,0.465],[0.468,0.44],[0.70,0.42],[0.94,0.40]], root.width, root.height, false) }
        }
    }
    // side light strips
    Shape {
        anchors.fill: parent; antialiasing: true
        visible: root.lightsOn
        ShapePath {
            strokeColor: root.stripColor; strokeWidth: Math.max(2, root.width * 0.012); fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathSvg { path: root.smooth([[0.07,0.46],[0.075,0.60],[0.10,0.74],[0.16,0.84]], root.width, root.height, false) }
        }
        ShapePath {
            strokeColor: root.stripColor; strokeWidth: Math.max(2, root.width * 0.012); fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathSvg { path: root.smooth([[0.885,0.16],[0.905,0.36],[0.94,0.58],[0.925,0.74],[0.85,0.84]], root.width, root.height, false) }
        }
    }

    // ----------------------------------------------------------------- buttons
    Repeater {
        model: root.buttons
        delegate: Item {
            id: mk
            required property var modelData
            readonly property bool active: root.selectedIndex === modelData.i || ma.containsMouse
            readonly property bool click: !modelData.wheel && !modelData.pill && !modelData.side && !modelData.chevron
            x: root.width * modelData.nx - width / 2
            y: root.height * modelData.ny - height / 2
            width:  modelData.wheel ? root.width * 0.085 : modelData.pill ? root.width * 0.055
                  : modelData.side ? root.width * 0.05 : modelData.chevron ? root.width * 0.085
                  : root.width * modelData.r * 2
            height: modelData.wheel ? root.width * 0.20 : modelData.pill ? root.width * 0.10
                  : modelData.side ? root.height * 0.07 : modelData.chevron ? root.width * 0.06 : width
            Rectangle {
                visible: !mk.modelData.chevron
                anchors.fill: parent
                radius: Math.min(width, height) / 2
                color: mk.active ? Theme.accent : (mk.click ? "transparent" : "#2A2E38")
                border.color: mk.active ? Qt.lighter(Theme.accent, 1.3) : "#3E4350"
                border.width: Math.max(1, width * 0.06)
                Behavior on color { ColorAnimation { duration: 90 } }
            }
            // wheel up / down: a small arrow above / below the wheel
            Shape {
                visible: !!mk.modelData.chevron
                anchors.fill: parent; antialiasing: true
                ShapePath {
                    readonly property real dir: mk.modelData.chevron || 1
                    strokeColor: mk.active ? Theme.accent : "#5A606D"
                    strokeWidth: Math.max(1.5, mk.width * 0.14); fillColor: "transparent"
                    capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                    PathPolyline {
                        path: {
                            var w = mk.width, h = mk.height, d = mk.modelData.chevron || 1
                            var top = d > 0 ? h * 0.25 : h * 0.75, bot = d > 0 ? h * 0.75 : h * 0.25
                            return [Qt.point(w * 0.2, bot), Qt.point(w * 0.5, top), Qt.point(w * 0.8, bot)]
                        }
                    }
                }
            }
            Column {
                anchors.centerIn: parent; spacing: parent.height * 0.12
                visible: mk.modelData.wheel === true
                Repeater { model: mk.modelData.wheel ? 4 : 0
                           delegate: Rectangle { width: mk.width * 0.5; height: Math.max(1, mk.height * 0.04)
                                                 radius: height / 2; color: "#3E4350" } }
            }
            MouseArea {
                id: ma
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.buttonActivated(mk.modelData.i, mk.modelData.name)
            }
        }
    }
}
