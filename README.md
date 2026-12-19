# Zyxel OpenWrt 25.12 overlay

Builds OpenWrt 25.12 for Zyxel access points. The layout follows TIP OpenWiFi's
[wlan-ap](https://github.com/Telecominfraproject/wlan-ap): a pinned OpenWrt
release, a patch series on top, an extra package feed, and per-device profiles.
The build script, the release and the shared profiles come from the
[framework](https://github.com/chiouss/zyxel-openwrt-build) in `build/`, which
[zyxel-openwrt-nxc2500](https://github.com/chiouss/zyxel-openwrt-nxc2500) shares.

Current added supported models:
- ipq40xx: NWA1123ACv3/WAC500, WAC500H
- ipq50xx: NWA220AX-6E/WAX620D-6E, WAX640S-6E
- ipq807x: NWA110AX/WAX510D, NWA210AX/WAX610D/WAX630S, WAX650S
- filogic: WAX300H

## Layout

- `build/`: the framework (a git submodule), with the OpenWrt release the
  patches apply to (`build/openwrt.yml`) and the profiles every device
  includes (`release`, `openwrt-feeds`)
- `overlay.yml`: the patch folders, and the titles of the download page
- `patches-25.12/`: `git am` series applied on top of that release
- `feeds/zyxel/`: packages not available in OpenWrt 25.12
- `profiles/`: one profile per device, plus `zyxel-feed`
- `build.py`: link to `build/build.py`, which clones OpenWrt and applies the
  patches, regenerates them, configures the tree for a profile
  (`feeds.conf`, feeds, `.config`) and builds it

## Building

Install the
[OpenWrt build prerequisites](https://openwrt.org/docs/guide-developer/toolchain/install-buildsystem)
plus `python3-yaml`, clone this repository with its submodule
(`git clone --recurse-submodules`, or `git submodule update --init` in a
clone), then:

```sh
./build.py zyxel_wax300h
```

This clones OpenWrt on the first run (`--clone`) or rebases it afterwards
(`--rebase`), configures the tree for the profile and runs `make download`
and `make`. Arguments after `--` go to the final `make`, for example
`./build.py zyxel_wax300h -- V=s`. The rebase drops commits in `openwrt/`
that were not exported with `./build.py --update` (see below).

or step by step:

```sh
./build.py --clone          # --rebase on later runs
./build.py --setup zyxel_wac500h
make -C openwrt -j$(nproc) download
make -C openwrt -j$(nproc)
```

Images end up in `openwrt/bin/targets/<target>/<subtarget>/`.
`./build.py --list` shows the available profiles, `./build.py --clean`
removes the feeds and `.config` from the tree and `./build.py --help`
lists all actions and options.

## Image configuration

The images have the configuration of the official OpenWrt release images,
see the framework's README.

## Changing the patches

`openwrt/` is a normal git checkout with one commit per patch. Edit, amend or
add commits there, then regenerate the series:

```sh
./build.py --update
```

`--rebase` resets `openwrt/` to the pinned tag and re-applies
`patches-25.12/`, dropping any commits that were not exported with
`--update` first.

To move to a newer 25.12 release, move `build/` to a framework commit with
that release, run `./build.py --rebase`, resolve any conflicts in `openwrt/`
and run `./build.py --update`.

## License

The patches and packages follow OpenWrt's licensing (GPL-2.0 unless stated
otherwise).
