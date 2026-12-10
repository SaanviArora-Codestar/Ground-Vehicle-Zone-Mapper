# IBM Bob Usage Guide - Ground Vehicle Zone Mapper

This document explains how **IBM Bob** assisted in building the **Ground Vehicle Zone Mapper** application.

## 1. Role & Persona Definition
IBM Bob operated as a **Senior Python Desktop Developer** specializing in grid cell color mapping, vehicle restriction logic, and canvas layout tools in Tkinter.

## 2. Prompt Engineering Strategy
* **Zoning Rule Engine:** Instructed Bob to maintain a dictionary mapping road grid cells to allowed vehicle categories, displaying warning highlights if restricted vehicles enter unauthorized paths.
* **Color Coding:** Applied distinct fill colors to roads based on active vehicle category filters.

## 3. Iterative Refinement & Collaboration Workflow
1. **Map Viewport:** Created an apron road grid canvas.
2. **Vehicle Brush:** Bound click-and-paint actions to assign vehicle eligibility categories to road tiles.
3. **Rule Validator:** Added audit checks confirming compliance with airport safety clearance rules.

## 4. Verification & Testing
Tested road tile coloring loops and verified restriction enforcement logic.