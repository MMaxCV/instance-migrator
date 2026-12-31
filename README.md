# Migrador de instancias para MultiMC

**Español** | [English](README.en.md)

Crea una instancia nueva de [MultiMC](https://multimc.org/) a partir de otra. Tú eliges qué mods, configuraciones y mundos conservar, y el programa descarga de [Modrinth](https://modrinth.com/) la versión de cada mod para el Minecraft nuevo.

> Proyecto no oficial, sin afiliación con MultiMC, Mojang, Microsoft ni Modrinth.

![Lista de mods con la versión que se descargará de cada uno](docs/migrar.png)

## Descargar

Para Windows 10 u 11 de 64 bits:

1. Descarga el `.zip` desde *Releases* y descomprímelo entero.
2. Abre `MigradorInstancias.exe`. No lo separes de la carpeta `_internal`.
3. Si no encuentra tu MultiMC, pulsa **Carpeta de MultiMC…** y elige la carpeta donde está `MultiMC.exe`.

El programa no está firmado, así que Windows puede mostrar "Windows protegió su PC". Antes de abrirlo puedes comparar el SHA-256 del `.zip` con el archivo `.sha256` publicado junto a él:

```powershell
Get-FileHash .\MigradorInstancias-1.2.0-windows-x64.zip
```

## Migrar una instancia

1. Elige la instancia de origen, el nombre nuevo, la versión de Minecraft y el cargador de mods.
2. Marca lo que quieres conservar en **Mods**, **Configuraciones**, **Mundos** y **Otros** (controles, servidores, resource packs…).
3. Pulsa **Crear instancia**, revisa el resumen y confirma.

La instancia original no se modifica. Consérvala hasta comprobar que la nueva funciona: Minecraft actualiza los mundos copiados al abrirlos, y esas copias ya no sirven en la versión anterior.

## Añadir mods

**Buscar mods…** busca en Modrinth y añade los que marques a una instancia existente, junto con las dependencias que falten. No reemplaza ni actualiza los mods que ya tienes.

Si ya tienes el mod descargado, usa **Añadir archivo .jar…** en esa misma ventana. El programa copia el archivo y avisa si es para otro cargador, pero no comprueba la versión de Minecraft ni las dependencias.

![Buscador de mods](docs/buscar.png)

## Idiomas

El programa está en español e inglés. Al abrirlo usa el idioma de Windows (inglés si no está disponible) y puedes cambiarlo con el selector que hay debajo de **Carpeta de MultiMC…**.

Para añadir otro idioma no hace falta programar:

1. Copia [idiomas/en.json](idiomas/en.json) con el código del idioma: `fr.json`, `pt-br.json`…
2. Traduce solo el texto de la derecha de cada línea. Deja igual el de la izquierda y lo que va entre llaves, como `{version}`. En `_idioma` escribe el nombre que se verá en el selector y en `_miles`, el separador de miles.
3. Guárdalo en UTF-8 dentro de `%APPDATA%\MigradorInstancias\idiomas` y vuelve a abrir el programa.

Lo que no traduzcas aparece en inglés. Si el idioma no sale en el selector, el archivo tiene un error de formato, normalmente una coma o unas comillas. Para incluirlo en el programa, ponlo en la carpeta `idiomas` del proyecto; las pruebas comprueban que esté bien.

## Compatibilidad

| Cargador | Estado |
|---|---|
| Fabric | Probado: una instancia migrada con el programa abrió y funcionó en Minecraft 26.3 |
| Forge, NeoForge, Quilt | Experimental: crea la instancia y descarga los mods, pero no se ha probado abriendo el juego |

- Solo reconoce mods publicados en Modrinth. Los demás aparecen sin marcar para que los revises.
- Usa la versión más reciente de cada mod, aunque sea beta o alpha, y lo indica en la lista.
- Funciona con MultiMC. Otros programas parecidos, como Prism Launcher, no están soportados.

## Privacidad

El programa consulta los servidores de MultiMC (versiones de Minecraft y cargadores) y de Modrinth (mods). A Modrinth se envían los hashes de tus mods, la versión, el cargador y lo que escribes en el buscador. No se envían tus mundos, tus configuraciones ni tu cuenta de Minecraft, y no hay estadísticas de uso.

La carpeta de MultiMC y el idioma que elijas se guardan en `%APPDATA%\MigradorInstancias`.

## Usar o compilar desde el código

Requiere Windows y Python 3.11 o posterior con Tkinter. Para usarlo no hay que instalar nada más: abre `Migrador.bat`.

```powershell
python -m unittest pruebas                             # pruebas, sin conexión
pwsh -File construir.ps1 -Repositorio usuario/proyecto # genera el .zip en dist
```

`-Repositorio` identifica tu versión ante Modrinth, como pide su [documentación](https://docs.modrinth.com/api/). Si publicas una versión modificada, usa el tuyo.

## Licencia

[MIT](LICENSE). Los mods se descargan de Modrinth y conservan la licencia de sus autores.
