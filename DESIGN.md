---
name: NeoMidra
description: Steam game setup and manifest tool with a minimalist Simple UI and a full-featured Advanced UI.
colors:
  simple-bg: "#0e1113"
  simple-surface: "#15191c"
  simple-surface-hover: "#1b2024"
  simple-border: "#272e33"
  simple-fg: "#edf1f3"
  simple-muted: "#98a4ac"
  simple-accent: "#d7b46a"
  simple-accent-light: "#e4c785"
  simple-accent-deep: "#a96a2a"
  simple-danger: "#ff4d4f"
  simple-danger-soft: "rgba(255, 77, 79, 0.12)"
  simple-on-danger: "#ffffff"
  simple-accent-soft: "rgba(215, 180, 106, 0.12)"
  simple-on-accent: "#1a1509"
  simple-shadow: "rgba(0, 0, 0, 0.5)"
  advanced-accent: "{legacy theme tokens in sff/webui/css/themes.css}"
typography:
  display-xl:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "64px"
    fontWeight: 600
    lineHeight: 1.05
    letterSpacing: "-0.03em"
  display-md:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "40px"
    fontWeight: 600
    lineHeight: 1.05
    letterSpacing: "-0.03em"
  display:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "38px"
    fontWeight: 600
    lineHeight: 1.15
    letterSpacing: "-0.025em"
  display-sm:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "28px"
    fontWeight: 600
    lineHeight: 1.15
    letterSpacing: "-0.025em"
  title-md:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "22px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.015em"
  title-sm:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "0em"
  label-lg:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "0em"
  body-lg:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "0em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "0em"
  helper:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.45
    letterSpacing: "0em"
  caption:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: "0em"
  eyebrow:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "0.12em"
rounded:
  xs: "4px"
  sm: "8px"
  md: "10px"
  lg: "12px"
  pill: "999px"
spacing:
  xs: "8px"
  sm: "10px"
  md: "16px"
  lg: "28px"
  xl: "64px"
components:
  action-row:
    backgroundColor: "{colors.simple-surface}"
    textColor: "{colors.simple-fg}"
    rounded: "{rounded.lg}"
    padding: "16px 20px"
    height: "82px"
  search-input:
    backgroundColor: "{colors.simple-surface}"
    textColor: "{colors.simple-fg}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "46px"
  primary-button:
    backgroundColor: "{colors.simple-accent}"
    textColor: "{colors.simple-on-accent}"
    rounded: "{rounded.md}"
    padding: "0 22px"
    height: "46px"
---

## Overview

NeoMidra ships two web UI modes. **Simple UI** is the default: a search-first view with a large centered wordmark and live Steam results; Setup appears only when LumaCore is missing, and a cog in the corner opens a compact settings panel. **Advanced UI** is the full interface with a sidebar, 37 themes, and every tool. Simple UI owns a fixed, restrained palette so theme choices in Advanced UI cannot change the default view.

## Colors

Near-black neutral ground (`simple-bg`), one step-up surface for interactive rows, hairline borders, and a single warm-gold accent derived from the app's existing Gold theme. State colours come from the accent tint, not new hues. Text is near-white with a muted secondary tone; all functional text is at least 11px, body copy 13–15px.

## Typography

System UI stack, no downloaded webfont. One display size (clamped 28–38px, weight 600, tight tracking) and a 13–15px body. Uppercase eyebrow at 11px with wide tracking marks the product name.

## Layout

A 640px column anchored below the top of the viewport so live results grow downward without moving the wordmark or search field. A centered text link leads to Advanced UI; the settings cog sits at the bottom right. The settings panel covers the view in place instead of opening another window. At 390px the column uses 18px gutters and the cog moves inwards.

## Elevation & Depth

No shadows. Depth comes from surface tone, a 1px border, and a subtle 1px lift on hover. The active panel dims and scales the landing view behind it instead of layering a drop shadow.

## Shapes

12px action rows, 10px inputs and buttons, 999px status pill. Icons are 22px inline SVG strokes inside a 42px tinted tile.

## Components

Action row (Setup / Search / Settings), search input with primary button, result row with Add button, labelled checkbox row, text link back to Advanced UI. Every control has a visible `:focus-visible` ring and a target of at least 44px.

## Do's and Don'ts

Do let the world contribute type, palette, density, and one focus transition only. Do reuse Advanced UI's existing download and LumaCore flows. Don't add gradients, glows, decorative motion, or theme-dependent colours to Simple UI. Don't surface advanced controls here; link to them instead.
