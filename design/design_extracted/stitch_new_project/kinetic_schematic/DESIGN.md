# Design System Strategy: The Kinetic Schematic

## 1. Overview & Creative North Star
The North Star for this design system is **"The Kinetic Schematic."** 

We are moving away from the "SaaS Dashboard" trope of card-on-grey-backgrounds. Instead, we are treating the interface as a high-precision industrial instrument. The UI should feel like a live electrical blueprint—functional, dense, and humming with data. 

To achieve this, we break the "template" look through **Intentional Asymmetry**. Sidebars are high-density and utilitarian, while the central canvas is expansive and atmospheric. We use **Overlapping Logic**: transformation modals do not merely sit on top; they "plug in" to the workspace using semi-transparent glass layers and connector lines that maintain the visual flow even when the view is obstructed.

---

## 2. Colors & Tonal Depth
Our palette is rooted in a deep, nocturnal base (`surface: #060e20`) to allow our data "currents" (`primary: #85adff`) to pop with neon-like precision.

### The "No-Line" Rule
Standard 1px borders are strictly prohibited for sectioning. They clutter the technical schematic. Instead, define boundaries through **Background Color Shifts**:
*   A sidebar (`surface-container-high`) sits directly against the main canvas (`surface-dim`). 
*   A data preview header (`surface-container-highest`) defines its own edge against the grid body (`surface-container`).

### Surface Hierarchy & Nesting
Treat the UI as a physical stack of technical glass. 
*   **Base Layer:** `surface-dim` (#060e20) for the infinite canvas background.
*   **Infrastructure:** `surface-container` (#0f1930) for persistent sidebars.
*   **Active Nodes:** `surface-container-highest` (#192540) to make ETL nodes feel tactile and elevated.

### The "Glass & Gradient" Rule
Floating elements (like node inspectors or floating action toolbars) must use **Glassmorphism**. Apply `surface-variant` at 60% opacity with a `20px` backdrop blur. 
*   **Signature Texture:** Use a linear gradient on active mapping connections (from `primary` to `primary-container`) to simulate the "flow" of data.

---

## 3. Typography
We use a dual-font system to balance high-end editorial clarity with industrial data precision.

*   **Display & Headlines (Space Grotesk):** This is our "Editorial" voice. Its geometric, slightly wider stance suggests a high-tech, architectural feel. Use `display-md` for landing states and `headline-sm` for major workspace headers.
*   **Interface & Labels (Inter):** The workhorse. Inter provides maximum legibility at the high densities required for data mapping.
*   **The Technical Monospace (JetBrains Mono):** Reserved strictly for SQL editors, data previews, and coordinate systems. It signals "raw data" to the user's brain.

**Hierarchy as Identity:** Use `label-sm` in `primary-fixed` color for all technical metadata (e.g., "VARCHAR", "NULLABLE") to create a "coded" aesthetic.

---

## 4. Elevation & Depth
In "The Kinetic Schematic," depth is conveyed through light and atmosphere rather than drop-shadow "fuzz."

### The Layering Principle
Achieve lift by stacking tiers. Place a `surface-container-lowest` (#000000) input field inside a `surface-container-high` (#141f38) modal. This "recessed" look feels more like a machined physical interface than a flat web page.

### Ambient Shadows
For floating nodes on the canvas, use an ultra-diffused shadow:
*   `box-shadow: 0 12px 40px rgba(0, 0, 0, 0.5);`
*   The shadow should feel like a natural occlusion of the canvas's ambient glow.

### The "Ghost Border" Fallback
If visual separation is failing in high-density areas, use a **Ghost Border**: `outline-variant` (#40485d) at **15% opacity**. This provides a hint of structure without creating a "box" feel.

---

## 5. Components

### Node-Based Elements (The Core)
Nodes are the heart of the system.
*   **Body:** `surface-container-highest` with a 2px `primary` top-border to indicate "Active" status.
*   **Connectors:** Circular ports using `primary_dim`. On hover, they should glow using a 4px `primary` blur.
*   **Spacing:** Use `spacing-4` (0.9rem) for internal node padding to keep the density professional.

### Data Grids
*   **Header:** `surface-container-low` with `label-md` uppercase text.
*   **No Dividers:** Separate rows using a 1px gap that reveals the `surface-container-lowest` background.
*   **Selection:** Use `primary-container` at 20% opacity for selected rows; never a solid bar.

### Buttons & Inputs
*   **Primary Button:** A gradient fill from `primary` to `primary_container`. No border. `rounded-md` (0.375rem).
*   **Tertiary/Ghost:** `on-surface-variant` text. On hover, shift background to `surface-bright`.
*   **Input Fields:** `surface-container-lowest` fill. Use a `primary` 1px bottom-border *only* when focused to simulate an active terminal line.

### Transformation Modals
*   **Visual Weight:** Use `xl` (0.75rem) rounded corners.
*   **Backdrop:** `surface-dim` at 80% opacity with a heavy blur to keep the focus on the logic flow while maintaining the "Kinetic" context of the canvas behind it.

---

## 6. Do’s and Don’ts

### Do:
*   **Do** use `primary_fixed_dim` for inactive but connected lines to show "potential" flow.
*   **Do** use asymmetrical layouts in sidebars (e.g., left-aligned labels with right-aligned technical values) to create an editorial, high-end feel.
*   **Do** leverage the `secondary` (Green) and `tertiary` (Amber) colors only for status; let the `primary` Blue lead the visual narrative.

### Don’t:
*   **Don’t** use standard "Grey" for shadows. Use `surface-container-lowest` or a tinted transparent `on-surface`.
*   **Don’t** use 100% opaque borders to separate sections. Use the **No-Line Rule**.
*   **Don’t** use "Inter" for Display/Headline text. It's too "standard." Keep the personality in Space Grotesk.
*   **Don’t** use card dividers. Use `spacing-6` or `spacing-8` to let the content breathe within its container.