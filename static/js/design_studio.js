(function () {
  "use strict";

  var VASTU_DEFAULTS = {
    north: "north",
    south: "south",
    east: "east",
    west: "west",
    northeast: "northeast",
    southeast: "east",
    northwest: "north",
    southwest: "south"
  };

  function toggleConditionalFields() {
    var roadSel = document.getElementById("road-direction-select");
    var secWrap = document.getElementById("secondary-road-wrap");
    if (roadSel && secWrap) {
      var val = (roadSel.value || "").toLowerCase();
      var isCorner = ["northeast", "southeast", "northwest", "southwest"].indexOf(val) !== -1;
      secWrap.classList.toggle("is-hidden", !isCorner);
    }

    var shapeSel = document.getElementById("plot-shape-select");
    var customWrap = document.getElementById("custom-area-wrap");
    if (shapeSel && customWrap) {
      customWrap.classList.toggle("is-hidden", shapeSel.value !== "irregular");
    }
  }

  function applyVastuDefaultsForRoad() {
    var roadSel = document.getElementById("road-direction-select");
    var roadVal = roadSel ? (roadSel.value || "north").toLowerCase() : "north";
    var defaults = {
      entrance_zone: VASTU_DEFAULTS[roadVal] || "north",
      kitchen_zone: "southeast",
      master_bedroom_zone: "southwest",
      bedrooms_zone: "northwest",
      pooja_zone: "northeast",
      toilets_zone: "northwest",
      staircase_zone: "south",
      ugt_zone: "northeast",
      oht_zone: "southwest",
      septic_zone: "northwest"
    };
    Object.keys(defaults).forEach(function (name) {
      var el = document.querySelector('[name="' + name + '"]');
      if (el) {
        el.value = defaults[name];
      }
    });
  }

  function loadG2TestScenario() {
    var values = {
      display_unit: "ft",
      plot_length: "60",
      plot_width: "40",
      plot_shape: "rectangular",
      custom_plot_area: "",
      road_direction: "north",
      road_width: "30",
      secondary_road_width: "",
      north_direction: "North",
      category: "Residential",
      proposed_floors: "3",
      front_setback: "5",
      rear_setback: "5",
      left_setback: "4",
      right_setback: "4",
      max_ground_coverage_pct: "60",
      max_far: "2.0",
      proposed_ground_footprint: "1200",
      bedrooms_per_floor: "3",
      bathrooms_per_floor: "2",
      kitchen_per_floor: "1",
      living_dining: "1",
      pooja_room: "1",
      parking_spaces: "2",
      balcony: "2",
      staircase: "1",
      lift_required: "0",
      utility_room: "1",
      terrace: "1"
    };
    Object.keys(values).forEach(function (name) {
      var el = document.querySelector('[name="' + name + '"]');
      if (el) {
        el.value = values[name];
      }
    });
    toggleConditionalFields();
    applyVastuDefaultsForRoad();
  }

  document.addEventListener("DOMContentLoaded", function () {
    var roadSel = document.getElementById("road-direction-select");
    var shapeSel = document.getElementById("plot-shape-select");
    if (roadSel) {
      roadSel.addEventListener("change", toggleConditionalFields);
    }
    if (shapeSel) {
      shapeSel.addEventListener("change", toggleConditionalFields);
    }
    toggleConditionalFields();

    var loadBtn = document.getElementById("btn-load-g2-sample");
    if (loadBtn) {
      loadBtn.addEventListener("click", loadG2TestScenario);
    }

    var vastuBtn = document.getElementById("btn-vastu-defaults");
    if (vastuBtn) {
      vastuBtn.addEventListener("click", applyVastuDefaultsForRoad);
    }
  });
})();
