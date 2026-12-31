# Instance Migrator for MultiMC

[Español](README.md) | **English**

Creates a new [MultiMC](https://multimc.org/) instance from an existing one. You choose which mods, configs and worlds to keep, and the program downloads the right version of each mod for the new Minecraft version from [Modrinth](https://modrinth.com/).

> Unofficial project, not affiliated with MultiMC, Mojang, Microsoft or Modrinth.

![Mod list showing the version that will be downloaded for each one](docs/migrar.en.png)

## Download

For 64-bit Windows 10 or 11:

1. Download the `.zip` from *Releases* and extract all of it.
2. Open `MigradorInstancias.exe`. Keep it next to the `_internal` folder.
3. If it can't find your MultiMC, click **MultiMC folder…** and choose the folder that contains `MultiMC.exe`.

The program is not signed, so Windows may show "Windows protected your PC". Before opening it, you can compare the SHA-256 of the `.zip` with the `.sha256` file published next to it:

```powershell
Get-FileHash .\MigradorInstancias-1.2.1-windows-x64.zip
```

## Migrate an instance

1. Choose the source instance, the new name, the Minecraft version and the mod loader.
2. Check what you want to keep under **Mods**, **Configs**, **Worlds** and **Other** (controls, servers, resource packs…).
3. Click **Create instance**, review the summary and confirm.

The original instance is not modified. Keep it until you have checked that the new one works: Minecraft upgrades the copied worlds when it opens them, and those copies no longer work in the previous version.

## Add mods

**Find mods…** searches Modrinth and adds the mods you check to an existing instance, along with any missing dependencies. It doesn't replace or update the mods you already have.

If you have already downloaded the mod, use **Add .jar file…** in the same window. The program copies the file and warns you if it is for another mod loader, but it doesn't check the Minecraft version or the dependencies.

![Mod search window](docs/buscar.en.png)

## Languages

The program is available in Spanish and English. It starts in your Windows language (or English if that isn't available), and you can change it with the selector below **MultiMC folder…**.

You can add another language without programming:

1. Copy [idiomas/en.json](idiomas/en.json) and name it after the language code: `fr.json`, `pt-br.json`…
2. Translate only the text on the right of each line. Leave the text on the left (the Spanish original) and anything in braces, such as `{version}`, unchanged. Set `_idioma` to the name shown in the selector and `_miles` to the thousands separator.
3. Save it as UTF-8 in `%APPDATA%\MigradorInstancias\idiomas` and reopen the program.

Anything you don't translate appears in English. If the language is missing from the selector, the file has a formatting error, usually a comma or a quotation mark. To include it in the program, put it in the project's `idiomas` folder; the tests check that it is valid.

## Compatibility

| Mod loader | Status |
|---|---|
| Fabric | Tested: an instance migrated with the program opened and worked in Minecraft 26.3 |
| Forge, NeoForge, Quilt | Experimental: it creates the instance and downloads the mods, but this hasn't been tested by opening the game |

- It only recognizes mods published on Modrinth. Any others appear unchecked so you can review them.
- It uses the latest version of each mod, even if it is a beta or alpha, and says so in the list.
- It works with MultiMC. Similar programs, such as Prism Launcher, are not supported.

## Privacy

The program contacts MultiMC's servers (Minecraft and mod loader versions) and Modrinth's (mods). Modrinth receives the hashes of your mods, the version, the mod loader and what you type in the search box. Your worlds, your configs and your Minecraft account are not sent, and there are no usage statistics.

The MultiMC folder and the language you choose are saved in `%APPDATA%\MigradorInstancias`.

## Run or build from source

Requires Windows and Python 3.11 or later with Tkinter. There is nothing else to install to use it: open `Migrador.bat`.

```powershell
python -m unittest pruebas                             # tests, offline
pwsh -File construir.ps1 -Repositorio user/project     # creates the .zip in dist
```

`-Repositorio` identifies your version to Modrinth, as its [documentation](https://docs.modrinth.com/api/) requires. If you publish a modified version, use your own.

## License

[MIT](LICENSE). Mods are downloaded from Modrinth and keep their authors' licenses.
