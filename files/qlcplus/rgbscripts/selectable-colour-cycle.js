/*
  Whitkirk stagebox — Selectable Colour Cycle RGB Matrix script.

  Palette, order and layout are script properties baked into each workspace
  zone RGB Matrix preset (Stagebox <zone> mixer …). On QLC+ 5.2.2 Stagebox
  selects a preset with setFunctionStatus. Timing is native Fade In / Out /
  Duration on each matrix function.
*/

(function () {
    var algo = new Object();
    algo.apiVersion = 2;
    algo.name = "Selectable Colour Cycle";
    algo.author = "Whitkirk Church stagebox";
    algo.acceptColors = 0;

    // BEGIN GENERATED COLOURS
    var PALETTE = [
        { key: "red", rgb: 0xff0000 },
        { key: "orange", rgb: 0xff8800 },
        { key: "yellow", rgb: 0xffff00 },
        { key: "lime", rgb: 0x88ff00 },
        { key: "green", rgb: 0x00ff00 },
        { key: "cyan", rgb: 0x00ffff },
        { key: "blue", rgb: 0x0000ff },
        { key: "purple", rgb: 0x8800ff },
        { key: "magenta", rgb: 0xff00ff },
        { key: "pink", rgb: 0xff88cc },
        { key: "warmWhite", rgb: 0xffd8a8 },
        { key: "white", rgb: 0xffffff }
    ];
    // END GENERATED COLOURS

    algo.enableRed = 1;
    algo.enableOrange = 1;
    algo.enableYellow = 1;
    algo.enableLime = 0;
    algo.enableGreen = 1;
    algo.enableCyan = 0;
    algo.enableBlue = 1;
    algo.enablePurple = 0;
    algo.enableMagenta = 0;
    algo.enablePink = 0;
    algo.enableWarmWhite = 1;
    algo.enableWhite = 1;
    algo.order = 0;
    algo.layout = 0;

    algo.properties = new Array();

    function pushToggleProp(name, display, writeName, readName) {
        algo.properties.push(
            "name:" + name + "|type:list|display:" + display +
            "|values:Off,On|write:" + writeName + "|read:" + readName
        );
    }

    pushToggleProp("enableRed", "Red", "setEnableRed", "getEnableRed");
    pushToggleProp("enableOrange", "Orange", "setEnableOrange", "getEnableOrange");
    pushToggleProp("enableYellow", "Yellow", "setEnableYellow", "getEnableYellow");
    pushToggleProp("enableLime", "Lime", "setEnableLime", "getEnableLime");
    pushToggleProp("enableGreen", "Green", "setEnableGreen", "getEnableGreen");
    pushToggleProp("enableCyan", "Cyan", "setEnableCyan", "getEnableCyan");
    pushToggleProp("enableBlue", "Blue", "setEnableBlue", "getEnableBlue");
    pushToggleProp("enablePurple", "Purple", "setEnablePurple", "getEnablePurple");
    pushToggleProp("enableMagenta", "Magenta", "setEnableMagenta", "getEnableMagenta");
    pushToggleProp("enablePink", "Pink", "setEnablePink", "getEnablePink");
    pushToggleProp("enableWarmWhite", "Warm White", "setEnableWarmWhite", "getEnableWarmWhite");
    pushToggleProp("enableWhite", "White", "setEnableWhite", "getEnableWhite");

    algo.properties.push(
        "name:order|type:list|display:Order|values:Sequence,Random|write:setOrder|read:getOrder"
    );
    algo.properties.push(
        "name:layout|type:list|display:Layout|values:Together,Mixed|write:setLayout|read:getLayout"
    );

    function bindEnable(field) {
        algo["setEnable" + field] = function (v) {
            algo["enable" + field] = (v === "On") ? 1 : 0;
        };
        algo["getEnable" + field] = function () {
            return algo["enable" + field] ? "On" : "Off";
        };
    }

    bindEnable("Red");
    bindEnable("Orange");
    bindEnable("Yellow");
    bindEnable("Lime");
    bindEnable("Green");
    bindEnable("Cyan");
    bindEnable("Blue");
    bindEnable("Purple");
    bindEnable("Magenta");
    bindEnable("Pink");
    bindEnable("WarmWhite");
    bindEnable("White");

    algo.setOrder = function (v) {
        algo.order = (v === "Random") ? 1 : 0;
    };
    algo.getOrder = function () {
        return algo.order ? "Random" : "Sequence";
    };

    algo.setLayout = function (v) {
        algo.layout = (v === "Mixed") ? 1 : 0;
    };
    algo.getLayout = function () {
        return algo.layout ? "Mixed" : "Together";
    };

    function enabledRgbList() {
        var list = [];
        var i;
        for (i = 0; i < PALETTE.length; i++) {
            var p = PALETTE[i];
            var field = p.key === "warmWhite" ? "enableWarmWhite" :
                "enable" + p.key.charAt(0).toUpperCase() + p.key.slice(1);
            if (algo[field]) {
                list.push(p.rgb);
            }
        }
        return list;
    }

    function hash32(a, b) {
        var h = ((a * 2654435761) >>> 0);
        if (b !== undefined) {
            h = (h ^ ((b * 2246822519) >>> 0)) >>> 0;
        }
        return h >>> 0;
    }

    function cellIndex(x, y, width) {
        return y * width + x;
    }

    function sequenceIndex(step, cellKey, n) {
        return (step + cellKey) % n;
    }

    function randomIndex(step, cellKey, n) {
        if (n <= 1) {
            return 0;
        }
        var idx = hash32(step, cellKey) % n;
        var prev = hash32(step - 1, cellKey) % n;
        if (idx === prev) {
            idx = (idx + 1) % n;
        }
        return idx;
    }

    algo.rgbMapStepCount = function (width, height) {
        var n = Math.max(1, enabledRgbList().length);
        return Math.max(3600, n * width * height);
    };

    algo.rgbMap = function (width, height, rgb, step) {
        var map = new Array(height);
        var colors = enabledRgbList();
        var n = colors.length;
        var y;
        var x;
        if (n === 0) {
            for (y = 0; y < height; y++) {
                map[y] = new Array(width);
                for (x = 0; x < width; x++) {
                    map[y][x] = 0;
                }
            }
            return map;
        }

        var together = algo.layout === 0;
        var random = algo.order === 1;
        for (y = 0; y < height; y++) {
            map[y] = new Array(width);
            for (x = 0; x < width; x++) {
                var cellKey = together ? 0 : cellIndex(x, y, width);
                var pick;
                if (random) {
                    pick = randomIndex(step, cellKey, n);
                } else {
                    pick = sequenceIndex(step, cellKey, n);
                }
                map[y][x] = colors[pick];
            }
        }
        return map;
    };

    return algo;
}());
