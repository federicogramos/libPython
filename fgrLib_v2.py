##==============================================================================
## Filename: fgrLib_v2.py
## Version: 20261202
##==============================================================================
## Evoluciona a fgrLib (v1, descartada) agregando el objeto Informe para
## exportar bloques de contenido desde archivos .md / .tex (input_files/).
## Usa los archivos relativos al pwd (dir de compilacion = dir del .ipynb).
##
## Uso en el notebook (el setup se inyecta automaticamente al compilar):
##   informe = Informe()
##   informe.out("ejemplo1.md", "answer")   # .md  => markdown, wrap <answer>
##   informe.out("ejemplo2.tex")            # .tex => LaTeX literal (verbatim)
##
## -- Tablas markdown: se convierten al template estandar (tabular con
##    reglas, header/filas coloreadas, table[H]); caption opcional = linea
##    **bold** inmediatamente anterior a la tabla.
## -- img() agrega una figura (img/ por defecto, caption = nombre del archivo);
##    resize opcional ajusta la escala (1 = 100% => 0.85\textwidth, 0.5 = 50%).
##    Comparte el contador NNNN con out().
## -- Imagenes en .md: ![alt](ruta) => figure[H]. Ruta: la directa o bajo img/.
##    Escala con la directiva <!-- image: N --> en la linea previa (igual que
##    las tablas); caption = linea *cursiva* siguiente (si no, el alt).
## -- Bloques de codigo (```lang): la directiva <!-- code: background =
##    {r, g, b} --> en la linea previa fuerza el color de fondo (rgb 0-1 o
##    0-255). En bloques <code ...>: atributo background="r, g, b".
## -- Comentarios HTML <!-- ... -->: se ocultan del PDF (se quedan en el .md).
## Anotaciones de formato:
## -- Párrafos se separan cuando tengo nueva linea en el medio como "espaciador".
## -- Por defecto no hay margen en 1er linea de parrafo. Usar &emsp; de ser
##    necesario.
import os
import json
import re
import subprocess
import shutil

import sys
import os
import warnings
from nbconvert.preprocessors import ExecutePreprocessor
from nbconvert.preprocessors import CellExecutionError

import nbformat
LIB_DIR = os.path.dirname(os.path.abspath(__file__))


#===============================================================================
# CLASE Informe | Exportacion de bloques de contenido desde archivos
#===============================================================================
# Un unico objeto Informe() para todo el notebook (sin nombre: no importa).
# Cada out()/img() agrega el SIGUIENTE bloque y el PDF imprime los bloques en
# el orden de las llamadas: el notebook es la unica fuente de verdad del PDF.
#
#   informe = Informe()
#   informe.out("ejemplo1.md", "answer")   # .md  => markdown, wrap <answer>
#   informe.out("ejemplo2.tex")            # .tex => LaTeX literal (verbatim)
#
# Reglas:
# -- Nombre de salida del bloque: ipynb.out/NNNN_nombre_de_entrada.tex donde
#    NNNN = contador global (orden de llamada, compartido por out() e img()).
#    El nombre del archivo de entrada es arbitrario: solo identifica el
#    bloque para el usuario (no tiene otro significado).
# -- .md  : se procesa con la conversion markdown -> latex al momento de la
#           llamada. Los tokens {nombre} se reemplazan con las variables
#           globales del notebook.
# -- .tex : se emite VERBATIM (sin conversion alguna).
# -- wrap="answer" envuelve el bloque en un entorno <answer> (caja de respuesta).
# -- show (opcion) en out(): 'preview' (3 lineas no vacias, por defecto), 'all'
# (todo) o 'none' (silencio total). Solo cambia el output visual del notebook.
# -- Tablas markdown: template estandar (table[H], header/filas coloreadas);
#    caption opcional = linea **bold** inmediatamente anterior a la tabla.
# -- img() agrega una figura (img/ por defecto, caption = nombre del archivo);
#    resize opcional ajusta la escala (1 = 100% => 0.85\textwidth, 0.5 = 50%).
# -- Imagenes en .md: ![alt](ruta) => figure[H]. Ruta: la directa o bajo img/
#    (por defecto). Escala con <!-- image: N --> en la linea previa; caption =
#    linea *cursiva* despues de la imagen (si no, el alt).
# -- Bloques de codigo: <!-- code: background = {r, g, b} --> en la linea
#    previa al fence fuerza el color de fondo (rgb 0-1 o 0-255); en bloques
#    <code ...> usar el atributo background="r, g, b".
# -- Comentarios HTML <!-- ... -->: se ocultan del PDF (se quedan en el .md).
# -- Busca los archivos en input_files/ (directorio por defecto) o como ruta
#    relativa al directorio del notebook.
class Informe:

	DIR_INPUT = "input_files"   ## Directorio por defecto de los archivos a incluir.

	def __init__(self):
		## Un unico Informe para todo el notebook: el contador es global y el
		## orden de ejecucion de las celdas define el orden de los bloques.
		self._count = 0
		self._base_dir = os.getcwd()

	def _resolver(self, filename):
		candidates = []
		if os.path.isabs(filename):
			candidates.append(filename)
		else:
			candidates.append(os.path.join(self._base_dir, self.DIR_INPUT, filename))
			candidates.append(os.path.join(self._base_dir, filename))
		for ruta in candidates:
			if os.path.isfile(ruta):
				return ruta
		## Sin extension: intentar imagenes comunes (protocolo img()).
		if "." not in os.path.basename(filename):
			for ext in (".png", ".jpg", ".jpeg", ".pdf"):
				for base in candidates:
					if os.path.isfile(base + ext):
						return base + ext
		raise FileNotFoundError(
			f"El archivo '{filename}' no se encontro (buscado en: {', '.join(candidates)}).")

	@staticmethod
	def _sustituir_tokens(texto, env):
		def rep(m):
			nombre = m.group(1)
			return str(env[nombre]) if nombre in env else m.group(0)
		return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", rep, texto)

	@staticmethod
	def _sustituir_tokens_pct(texto, env):
		## Tokens %nombre% (para .tex): mismo esquema, reemplaza solo los conocidos.
		def rep(m):
			nombre = m.group(1)
			return str(env[nombre]) if nombre in env else m.group(0)
		return re.sub(r"%([a-zA-Z_][a-zA-Z0-9_]*)%", rep, texto)

	@staticmethod
	def _stem(filename):
		## Nombre de salida del bloque: basename sin extension, saneado para
		## que sea seguro como nombre de archivo .tex. Solo identifica el
		## bloque para el usuario (no tiene otro significado).
		nombre = os.path.basename(filename)
		nombre = os.path.splitext(nombre)[0]
		return re.sub(r"[^A-Za-z0-9_.\-]", "_", nombre)

	def out(self, filename, wrap=None, show="preview"):
		"""Exporta el contenido de 'filename' como el siguiente bloque del
		informe (el PDF imprime los bloques en el orden de las llamadas).
		filename : .md (markdown) o .tex (LaTeX literal, verbatim). El
		nombre es arbitrario: solo identifica el bloque para el usuario;
		la salida es ipynb.out/NNNN_<nombre>.tex.
		wrap     : None o 'answer' (caja de respuesta).
		show     : 'preview' (3 lineas no vacias, por defecto), 'all'
		(bloque completo) o 'none' (silencio total).
		"""
		if show not in ("preview", "all", "none"):
			raise ValueError(f"show invalido: '{show}' (valores: 'preview', 'all', 'none').")
		if wrap is not None and wrap != "answer":
			raise ValueError(f"wrap invalido: '{wrap}' (solo se soporta 'answer').")
		ruta = self._resolver(filename)
		with open(ruta, "r", encoding="utf-8") as f:
			contenido = f.read()
			contenido = contenido.replace("\r\n", "\n").replace("\r", "\n")   ## Normalizar EOL.
		nombre_archivo = f"{self._count:04d}_{self._stem(filename)}.tex"
		self._count += 1
		## Variables globales de la celda que llama a out() (tokens {nombre}).
		try:
			env = sys._getframe(1).f_globals
		except Exception:
			env = {}
		if filename.lower().endswith(".tex"):
			## LaTeX literal: %VAR% con variables del notebook, sin conversion.
			latex_bloque = self._sustituir_tokens_pct(contenido, env).strip()
			preview = contenido
		else:
			## markdown: tokens {nombre}, wrap <answer> y conversion a LaTeX.
			md_bloque = self._sustituir_tokens(contenido, env).strip()
			if wrap:
				md_bloque = f"<answer>\n\n{md_bloque}\n\n</answer>"
			latex_bloque = traducir_a_latex(md_bloque)
			preview = md_bloque
		## El archivo de salida YA es LaTeX final: el .tex principal solo hace
		## \input de cada bloque en orden (ver generar_indice_informe).
		carpeta_out = os.path.join(self._base_dir, "ipynb.out")
		os.makedirs(carpeta_out, exist_ok=True)
		with open(os.path.join(carpeta_out, nombre_archivo), "w", encoding="utf-8", newline="\n") as f:
			f.write(latex_bloque + "\n")
		if show == "all":
			print(f"{preview}\n", flush=True)
		elif show == "preview":
			tot = [l for l in preview.splitlines() if l.strip()]
			vista = "\n".join(tot[:3])
			if len(tot) > 3:
				vista += f"\n... {nombre_archivo} - {len(tot)} lineas - show=\"all\" | show=\"none\""
			print(f"{vista}\n", flush=True)
		## show == "none": silencio total (no se imprime nada).

	def img(self, imagen, resize=1, wrap=None, show="preview"):
		"""Exporta una figura (entorno figure[H]) como el siguiente bloque
		del informe. Comparte el contador global con out() (se alternan en el
		orden en que se llaman). La salida es ipynb.out/NNNN_<nombre>.tex.
		imagen : ruta relativa al notebook (ej: '0010/floorplan_v0.png').
		Si no existe la ruta directa se prueba bajo img/ (por defecto);
		tambien se acepta sin extension: se prueba png/jpg/jpeg/pdf.
		resize : escala (1 = 100% => width=0.85\textwidth; 0.5 = 50%).
		wrap   : None o 'answer' (figura dentro de una caja de respuesta).
		show   : igual que out().
		Convenciones: caption = nombre de archivo sin extension; sin label."""
		if show not in ("preview", "all", "none"):
			raise ValueError(f"show invalido: '{show}' (valores: 'preview', 'all', 'none').")
		if not isinstance(resize, (int, float)) or isinstance(resize, bool) or resize <= 0:
			raise ValueError(f"resize invalido: {resize!r} (debe ser numerico positivo; 1 = 100%, 0.5 = 50%).")
		if wrap is not None and wrap != "answer":
			raise ValueError(f"wrap invalido: '{wrap}' (solo se soporta 'answer').")
		## Rutas candidatas: directa y con el directorio por defecto de
		## imagenes (img/ relativo al notebook).
		ruta = None
		for _cand in (imagen, os.path.join("img", imagen)):
			try:
				ruta = self._resolver(_cand)
				break
			except FileNotFoundError:
				continue
		if ruta is None:
			raise FileNotFoundError(
				f"La imagen '{imagen}' no se encontro (buscada directa y bajo img/).")
		rel = os.path.relpath(ruta, self._base_dir).replace(chr(92), '/')
		## stem: el original (para la caption, se escapa mas abajo) y el
		## saneado (para el nombre de archivo de salida).
		stem_caption = os.path.splitext(os.path.basename(imagen))[0]
		stem = self._stem(os.path.basename(imagen))
		## caption: stem con los caracteres especiales escapados (un '_' del
		## nombre de archivo sin escapar rompe la compilacion: 'Missing $ inserted').
		caption = (stem_caption.replace('\\', r'\textbackslash{}')
			.replace('&', r'\&').replace('%', r'\%')
			.replace('$', r'\$').replace('#', r'\#')
			.replace('_', r'\_').replace('{', r'\{').replace('}', r'\}'))
		nombre_archivo = f"{self._count:04d}_{stem}.tex"
		self._count += 1
		width = 0.85 * resize   ## resize=1 (100%) => 0.85\textwidth (comportamiento original).
		fig = (
			"\\begin{figure}[H]\n"
			"\\centering\n"
			f"\\includegraphics[width={width:.10g}\\textwidth]{{../{rel}}}\n"
			f"\\caption{{{caption}}}\n"
			"\\end{figure}"
		)
		## El archivo de salida YA es LaTeX final (ver generar_indice_informe).
		latex_bloque = fig if wrap is None else traducir_a_latex(f"<answer>\n\n{fig}\n\n</answer>")
		carpeta_out = os.path.join(self._base_dir, "ipynb.out")
		os.makedirs(carpeta_out, exist_ok=True)
		with open(os.path.join(carpeta_out, nombre_archivo), "w", encoding="utf-8", newline="\n") as f:
			f.write(latex_bloque + "\n")
		if show == "all":
			print(f"{fig}\n", flush=True)
		elif show == "preview":
			tot = [l for l in fig.splitlines() if l.strip()]
			vista = "\n".join(tot[:3])
			if len(tot) > 3:
				vista += f"\n... {nombre_archivo} - {len(tot)} lineas - show=\"all\" | show=\"none\""
			print(f"{vista}\n", flush=True)


	def __repr__(self):
		return f'Informe(proximo_bloque="{self._count:04d}")'



#===============================================================================
# Retorna el filename del archivo ipynb que actualmente esta corriendo. Funciona
# idealmente si solo hay 1 .ipynb en la carpeta actual. Si hay varios, retorna e
# l que tiene timestamp mas reciente.
#===============================================================================

def get_this_ipynb_filename():
	# Usamos os.getcwd() en lugar de "." para asegurar que lea el proyecto actual
	directorio_actual = os.getcwd()
	notebooks = [f for f in os.listdir(directorio_actual) if f.endswith(".ipynb")]
	if len(notebooks) == 1:
		return notebooks[0]
	elif len(notebooks) > 1:
		print("⚠ Múltiples .ipynb detectados. Usando el archivo modificado más recientemente.")
		# Agregamos la ruta completa para que os.path.getmtime no falle
		return max(notebooks, key=lambda x: os.path.getmtime(os.path.join(directorio_actual, x)))
	else:
		raise FileNotFoundError("❌ No .ipynb notebook file detected.")






import re

##===============================================================================
## DIRECTIVA DE BLOQUES DE CODIGO (<!-- code: ... --> / atributo background)
##===============================================================================
## Fuerza el color de fondo de un bloque de codigo (lstlisting). El color por
## defecto (codeBlockColor) viene del \lstset global del preamble; la directiva
## lo sobrepone por bloque:
##
##   <!-- code: background = {1, 1, 1} -->
##   ```tcl
##   source script/floorplan
##   ```
##
## El valor es {r, g, b} en rgb 0-1 (se acepta 0-255: se normaliza). Tambien
## se acepta como atributo de bloques <code ...>:
##   <code name="bash" background="1, 1, 1">
def _normalizar_rgb(valor):
	## "r, g, b" (0-1 o 0-255) => "r,g,b" en [0,1] (formato :g).
	partes = valor.split(',')
	if len(partes) != 3:
		raise ValueError(f"background: se esperan 3 componentes (r, g, b): '{valor}'.")
	vals = []
	for x in partes:
		try:
			v = float(x)
		except ValueError:
			raise ValueError(f"background: valor no numerico '{x.strip()}' en '{valor}'.")
		if v > 1:
			v /= 255.0
		if not 0.0 <= v <= 1.0:
			raise ValueError(f"background: valor fuera de rango [0,1] (o [0,255]): '{x.strip()}' en '{valor}'.")
		vals.append(f"{v:g}")
	return ','.join(vals)


def _color_spec_rgb(valor):
	## "r, g, b" (0-1 o 0-255) => especificacion xcolor \color[RGB]{R,G,B}.
	## Sintaxis probada: la forma de corchetes [RGB] con enteros 0-255.
	## (rgb{..}, RGB{..} y rgb!.. NO son sintaxis valida de xcolor.)
	vals = []
	for x in _normalizar_rgb(valor).split(','):
		vals.append(str(int(round(float(x) * 255.0))))
	return r"\color[RGB]{%s,%s,%s}" % tuple(vals)


def _directivo_code(directiva):
	## Contenido de <!-- code: ... --> => '' o ' background="r,g,b"' (normalizado)
	## como atributo extra para la etiqueta <code>. Claves no soportadas => error.
	_claves = re.findall(r'([A-Za-z_]+)\s*=', directiva)
	_desconocidas = [k for k in _claves if k != 'background']
	if _desconocidas:
		raise ValueError(
			"directiva <!-- code: ... -->: clave(s) no soportada(s) %s (soportadas: background)."
			% _desconocidas)
	_mbg = re.search(r'background\s*=\s*\{\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\}', directiva)
	if _claves and not _mbg:
		raise ValueError("directiva <!-- code: ... -->: 'background' requiere un valor {r, g, b}.")
	if not _mbg:
		return ''
	return ' background="%s"' % _normalizar_rgb(','.join(_mbg.groups()))


def traducir_a_latex(md_texto):
	## fgrLib_v2: sanitizar guion matematico unicode (U+2212) => guion comun.
	## pdflatex no soporta U+2212 y rompe la compilacion (Unicode character error).
	md_texto = md_texto.replace('\u2212', '-')

	ESP_CENTER_H1 = "1.0ex"
	ESP_CENTER_H2 = "0ex"
	ESP_CENTER_H3 = "0ex"
	ESP_CENTER_H4 = "-0.5ex"

	ESP_LEFT_H1   = "1.0ex"
	ESP_LEFT_H2   = "0ex"
	ESP_LEFT_H3   = "0ex"
	ESP_LEFT_H4   = "-0.5ex"

	# CONTROL DE ESPACIO ANTES DE LOS TÍTULOS (SUPERIOR)
	ESP_PRE_H1    = "3.0ex"   # Espacio antes de un título #
	ESP_PRE_H2    = "2.5ex"   # Espacio antes de un título ##
	ESP_PRE_H3    = "2.0ex"   # Espacio antes de un título ###
	ESP_PRE_H4    = "1.5ex"   # Espacio antes de un título ####

	ESP_CENTER_GENERIC = "0ex"
	ESP_BREAK = "-0.5ex"
	
	math_blocks = {}
	def placeholder(match):
		key = f"MATHBLOCKX{len(math_blocks)}X"
		math_blocks[key] = match.group(0)
		return key

	def proteger_titulo(bloque_latex):
		key = f"MATHBLOCKX{len(math_blocks)}X"
		math_blocks[key] = bloque_latex
		return key

	## <code name="bash" lbl="codigo_bash_00">. La label permite hacer referencias latex.
	def code_placeholder(match):
		key = f"MATHBLOCKX{len(math_blocks)}X"
		atributos = match.group(1) if match.group(1) else ""
		codigo_interno = match.group(2).strip('\n\r')
		
		# 1. Detectar el lenguaje (Tu lógica actual)
		match_lang = re.search(r'name=["\'](.*?)["\']', atributos)
		if match_lang:
			lang = match_lang.group(1).lower().strip()
			if lang in ["verilog", "vlog"]:
				estilo = "estiloVerilog"
			elif lang in ["c", "cpp", "c++"]:
				estilo = "estiloC"
			elif lang in ["python", "py"]:
				estilo = "estiloPython"
			elif lang in ["bash", "shell"]:
				estilo = "estiloBash"
			elif lang in ["diff"]:
				estilo = "estiloDiff"
			else:
				estilo = "estiloDefault" 
		else:
			#estilo = "estiloPython"
			estilo = "estiloDefault"
			

			
		# Atributo lbl="..." => referencia LaTeX; background="r, g, b" => color
		## de fondo del bloque (sobrepone codeBlockColor del \lstset global).
		match_lbl = re.search(r'lbl=["\'](.*?)["\']', atributos)
		match_bg = re.search(r'background=["\'](.*?)["\']', atributos)
		opciones_lst = f"style={estilo}"
		if match_lbl:
			opciones_lst += f",label={match_lbl.group(1).strip()}"
		## Se inyectan las opciones dinámicas en el entorno lstlisting.
		bloque = f"\\begin{{lstlisting}}[{opciones_lst}]\n{codigo_interno}\n\\end{{lstlisting}}"
		if match_bg:
			## El color de fondo se aplica con un \lstset LOCAL agrupado: el
			## parser de opciones del entorno [..] no tolera las comas de un
			## color [RGB]{..} (xcolor: "Undefined color"), y \lstset (xkeyval)
			## si las respeta. El grupo contiene la fuga para los siguientes
			## bloques.
			bloque = ("\\begingroup\n"
			          "\\lstset{backgroundcolor=" + _color_spec_rgb(match_bg.group(1).strip()) + "}\n"
			          + bloque + "\n"
			          "\\endgroup")
		math_blocks[key] = bloque
		return key

	## <latex> ... </latex> : codigo LaTeX LITERAL (passthrough verbatim).
	## Se protege ANTES que cualquier regla de markdown -> latex y se
	## restaura tal cual al final (sin escapes de '_' ni conversiones).
	## Es el "otro lado" del protocolo que produce lib/latex_out.py.
	def latex_passthrough_sub(match):
		key = f"MATHBLOCKX{len(math_blocks)}X"
		math_blocks[key] = match.group(1)
		return key

	# 0. PROTEGER BLOQUES <latex> (prioridad maxima: nada dentro se toca).
	## BLOQUES DE CODIGO FENCED (```lang ... ```) => <code name="lang">: se
	## corre ANTES de la proteccion <latex> para que el contenido (con sus
	## '$', '{' y '[' propios de scripts) quede protegido por code_placeholder.
	## Sanitizar no-ASCII: pdflatex + listings no soporta secuencias UTF-8 de
	## multi-byte dentro de lstlisting (rompe con 'Invalid UTF-8 byte sequence').
	## Se mapea a ASCII proximo; lo desconocido pasa a '?'.
	_CODE_ASCII = {
		'\u00B7': '*',    ## punto medio (diagramas ASCII art)
		'\u00D7': 'x',    ## x de multiplicar
		'\u00B5': 'u',    ## micro
		'\u03BC': 'u',    ## mu
		'\u00B0': ' deg', ## grado
		'\u00AB': '"',    ## comilla izquierda
		'\u00BB': '"',    ## comilla derecha
		'\u2013': '-',    ## guion medio
		'\u2014': '-',    ## guion largo
		'\u2026': '...',  ## puntos suspensivos
		'\u00A1': '!',    ## exclamacion invertida
		'\u00BF': '?',    ## interrogacion invertida
		'\u00E1': 'a', '\u00E9': 'e', '\u00ED': 'i', '\u00F3': 'o', '\u00FA': 'u',
		'\u00E2': 'a', '\u00EA': 'e', '\u00F4': 'o', '\u00FB': 'u',
		'\u00E0': 'a', '\u00E8': 'e', '\u00EC': 'i', '\u00F2': 'o', '\u00F9': 'u',
		'\u00F1': 'n', '\u00D1': 'N',
	}

	def _ascii_code(c):
		out = []
		for ch in c:
			out.append(ch if ord(ch) < 0x80 else _CODE_ASCII.get(ch, '?'))
		return ''.join(out)

	def _fence_sub(m):
		## m.group(1) = directiva <!-- code: ... --> en la linea previa (o None);
		## m.group(2) = lenguaje; m.group(3) = contenido.
		_lang = m.group(2).strip()
		_attr = f' name="{_lang}"' if _lang else ''
		if m.group(1) is not None:
			_attr += _directivo_code(m.group(1).strip())
		return f'<code{_attr}>\n{_ascii_code(m.group(3))}\n</code>'
	## La directiva <!-- code: ... --> debe ir en la linea inmediata previa al
	## fence (mismo patron que <!-- image: N --> y <!-- tabla: ... -->); admite
	## indentacion (ej: fences dentro de items de lista).
	md_texto = re.sub(r'(?:^[ \t]*<!--\s*code:\s*([^>\n]*?)-->[ \t\r]*\n[ \t]*)?```(\w*)\s*\n(.*?)```', _fence_sub, md_texto, flags=re.DOTALL | re.M)

	md_texto = re.sub(r'<latex>(.*?)</latex>', latex_passthrough_sub, md_texto, flags=re.DOTALL)

	##
	## fgrLib_v2: convertir caracteres unicode arriesgados a sus equivalentes
	## LaTeX (pdflatex + utf8.def no los conoce y rompen la compilacion con
	## 'Unicode character X not set up for use with LaTeX'). Los $...$ que se
	## inyectan no quedan traidos como matematica: la regla \$...\$ corrio
	## antes (con el contenido real ya protegido).
	_UNICODE_A_LATEX = {
		'\u2248': '$\\approx$',    ## casi igual a
		'\u2264': '$\\leq$',       ## menor o igual
		'\u2265': '$\\geq$',       ## mayor o igual
		'\u2260': '$\\neq$',       ## distinto
		'\u2261': '$\\equiv$',     ## identico
		'\u221A': '$\\sqrt{}$',    ## raiz cuadrada
		'\u221E': '$\\infty$',     ## infinito
		'\u2202': '$\\partial$',   ## derivada parcial
		'\u2205': '$\\varnothing$', ## vacio
		'\u00B1': '$\\pm$',        ## mas o menos
		'\u2194': '$\\leftrightarrow$', ## flecha doble izquierda-derecha
		'\u2229': '$\\cap$',         ## interseccion (curva tipo campana / maximo intermedio)
		'\u221D': '$\\propto$',      ## proporcional a
		## signo menos superindice: se reemplaza en PAREJA con el digito que lo
		## sigue (reemplazarlo solo cortaria el exponente: '10⁻³' no debe
		## quedar '10$^{-}$³'). La base '×10' queda en texto y el exponente
		## completo va a matematica: '×10⁻³' => '×10$^{-3}$'. Un '⁻' suelto
		## (sin digito mapeado detras) lo toma el bloque U+2070-U+209F de
		## abajo como fallback: \\textsuperscript{-}.
		'\u207B\u00B9': '$^{-1}$',   ## menos uno superindice
		'\u207B\u00B2': '$^{-2}$',   ## menos dos superindice
		'\u207B\u00B3': '$^{-3}$',   ## menos tres superindice
		'\u207B\u2074': '$^{-4}$',   ## menos cuatro superindice
		'\u207B\u2075': '$^{-5}$',   ## menos cinco superindice
		'\u207B\u2076': '$^{-6}$',   ## menos seis superindice
		'\u207B\u2077': '$^{-7}$',   ## menos siete superindice
		'\u207B\u2078': '$^{-8}$',   ## menos ocho superindice
		'\u207B\u2079': '$^{-9}$',   ## menos nueve superindice
		'\u0394': '$\\Delta$',     ## delta mayuscula
		'\u2026': '\\textellipsis', ## puntos suspensivos
		'\u2013': '--',              ## guion medio (en-dash)
		'\u2014': '---',             ## guion largo (em-dash)
		## Griegas (pdflatex + utf8 no las soporta): se pasan a matematica.
		'\u03B1': '$\\alpha$',   ## alpha
		'\u03B2': '$\\beta$',    ## beta
		'\u03B3': '$\\gamma$',   ## gamma
		'\u03B4': '$\\delta$',   ## delta
		'\u03B5': '$\\epsilon$', ## epsilon
		'\u03B8': '$\\theta$',   ## theta
		'\u03BB': '$\\lambda$',  ## lambda
		'\u03BC': '$\\mu$',      ## mu
		'\u03C0': '$\\pi$',      ## pi
		'\u03C1': '$\\rho$',     ## rho
		'\u03C3': '$\\sigma$',   ## sigma
		'\u03C4': '$\\tau$',     ## tau
		'\u03D5': '$\\upsilon$', ## upsilon
		'\u03C6': '$\\phi$',     ## phi
		'\u03C7': '$\\chi$',     ## chi
		'\u03C8': '$\\psi$',     ## psi
		'\u03C9': '$\\omega$',   ## omega
		'\u0393': '$\\Gamma$',   ## Gamma
		'\u0398': '$\\Theta$',   ## Theta
		'\u039B': '$\\Lambda$',  ## Lambda
		'\u039E': '$\\Xi$',      ## Xi
		'\u03A0': '$\\Pi$',      ## Pi
		'\u03A3': '$\\Sigma$',   ## Sigma
		'\u03A6': '$\\Phi$',     ## Phi
		'\u03A8': '$\\Psi$',     ## Psi
		'\u03A9': '$\\Omega$',   ## Omega
		## Superindices y subindices (bloque U+2070-U+209F): pdflatex + utf8
		## no los conoce. Se pasan a \textsuperscript/\textsubscript (modo
		## texto, pegados a la base sin espacios: "10^-6" =>
		## 10\textsuperscript{-}\textsuperscript{6}). Los superindices 1/2/3
		## (U+00B9/B2/B3) ya estan en Latin-1 y los cubre utf8.def.
		'\u2070': '\\textsuperscript{0}',  ## superindice 0
		'\u2074': '\\textsuperscript{4}',  ## superindice 4
		'\u2075': '\\textsuperscript{5}',  ## superindice 5
		'\u2076': '\\textsuperscript{6}',  ## superindice 6
		'\u2077': '\\textsuperscript{7}',  ## superindice 7
		'\u2078': '\\textsuperscript{8}',  ## superindice 8
		'\u2079': '\\textsuperscript{9}',  ## superindice 9
		'\u207A': '\\textsuperscript{+}',  ## superindice +
		'\u207B': '\\textsuperscript{-}',  ## superindice -
		'\u207C': '\\textsuperscript{=}',  ## superindice =
		'\u207D': '\\textsuperscript{(',  ## superindice (
		'\u207E': '\\textsuperscript{)',  ## superindice )
		'\u207F': '\\textsuperscript{n}',  ## superindice n
		'\u2080': '\\textsubscript{0}',    ## subindice 0
		'\u2081': '\\textsubscript{1}',    ## subindice 1
		'\u2082': '\\textsubscript{2}',    ## subindice 2
		'\u2083': '\\textsubscript{3}',    ## subindice 3
		'\u2084': '\\textsubscript{4}',    ## subindice 4
		'\u2085': '\\textsubscript{5}',    ## subindice 5
		'\u2086': '\\textsubscript{6}',    ## subindice 6
		'\u2087': '\\textsubscript{7}',    ## subindice 7
		'\u2088': '\\textsubscript{8}',    ## subindice 8
		'\u2089': '\\textsubscript{9}',    ## subindice 9
		'\u208A': '\\textsubscript{+}',    ## subindice +
		'\u208B': '\\textsubscript{-}',    ## subindice -
		'\u208C': '\\textsubscript{=}',    ## subindice =
		'\u208D': '\\textsubscript{(',    ## subindice (
		'\u208E': '\\textsubscript{)',    ## subindice )
		'\u2090': '\\textsubscript{a}',    ## subindice a
		'\u2091': '\\textsubscript{e}',    ## subindice e
		'\u2092': '\\textsubscript{o}',    ## subindice o
		'\u2093': '\\textsubscript{x}',    ## subindice x
		'\u2094': '\\textsubscript{e}',    ## subindice e (script, notacion e-10)
		'\u2095': '\\textsubscript{h}',    ## subindice h
		'\u2096': '\\textsubscript{k}',    ## subindice k
		'\u2097': '\\textsubscript{l}',    ## subindice l
		'\u2098': '\\textsubscript{m}',    ## subindice m
		'\u2099': '\\textsubscript{n}',    ## subindice n
		'\u209A': '\\textsubscript{p}',    ## subindice p
		'\u209B': '\\textsubscript{s}',    ## subindice s
		'\u209C': '\\textsubscript{t}',    ## subindice t
	}
	for _ch, _eq in _UNICODE_A_LATEX.items():
		md_texto = md_texto.replace(_ch, _eq)

	## TABLAS MARKDOWN (| a | b |) => <latex_table> (template estandar: tabular
	## con reglas verticales, header y filas coloreadas, table[H] centrada).
	## Se corre ANTES de la regla <latex_table> de abajo para reutilizar table_sub.
	## Convenciones:
	## -- caption opcional: la linea **bold** inmediatamente antes de la tabla
	##    pasa a ser el \caption (y se quita del cuerpo).
	## -- celdas soportan `mono`, **negrita**, *cursiva* y $matematica$
	##    (la matematica, el '%' y el unicode ya vienen procesados aqui).
	## -- si alguna columna es larga se usa tabularx{\textwidth} con columnas X
	##    para que el texto envuelva en vez de desbordar la pagina.
	RE_TAB = re.compile(r'^\s*\|.*\|\s*$')
	RE_SEP = re.compile(r'^\s*\|[\s:\-|]+\|\s*$')
	RE_CAP_BOLD = re.compile(r'^\s*\*\*(.+?)\*\*\s*$')
	## Directiva de tabla (comentario HTML propio, invisible en el md):
	## el contenido entero es la spec de columnas, tal cual se escribe:
	##   <!-- tabla: c c X p{5.2cm} -->        => sin barras verticales
	##   <!-- tabla: c | c | X -->             => con verticales, donde se escriban
	## Sin directiva: reja completa (bordes en todas las celdas).
	RE_TAB_DIR = re.compile(r'^\s*<!--\s*tabla\s*:\s*([^>]*?)\s*-->')

	def _celda_tex(celda):
		## El contenido de la tabla queda protegido (placeholder) ANTES de las
		## reglas globales de '%', unicode y '_', asi que se procesan aqui.
		c = celda.strip()
		c = c.replace('%', '\\%')
		for _ch, _eq in _UNICODE_A_LATEX.items():
			c = c.replace(_ch, _eq)
		c = re.sub(r'`(.*?)`', r'\\texttt{\1}', c)
		c = re.sub(r'\*\*(.*?)\*\*', r'\\textbf{\1}', c)
		c = re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)', r'\\textit{\1}', c)
		c = c.replace('_', '\\_')
		return c

	def _split_filas(linea_tabla):
		return [_celda_tex(c) for c in linea_tabla.strip().strip('|').split('|')]

	def _cuerpo_tabula(cab, filas, cols=""):
		"""cols: spec de columnas explicita, se usa TAL CUAL (parser fiel):
		'c c X p{5.2cm}' => sin barras verticales;
		'c | c | X' => verticales donde se escriban.
		Si viene vacia (sin directiva): heuristica (una columna es 'X' si
		alguna celda suya supera 30 caracteres) + reja completa por defecto
		(bordes en las 4 caras de cada celda).
		Entorno: tabularx{\textwidth} solo si la spec tiene al menos una
		columna X (tabularx sin X no reparte el ancho y deja una columna
		vacia extra al final); si no hay X => tabular comun (ancho natural;
		el float con \centering la centra igual)."""
		if not cols:
			if filas:
				anchos = [max(len(c) for c in col) for col in zip(cab, *filas)]
			else:
				anchos = [len(c) for c in cab]
			longas = [a > 30 for a in anchos]
			cols = ' '.join('X' if lg else 'c' for lg in longas)
			## defecto (sin directiva): reja completa, una '|' entre cada columna.
			cols = '|'.join([''] + cols.split() + [''])
		## con directiva: la spec va tal cual se escribio.
		if re.search(r'(?<![A-Za-z])X', cols):
			env_in = f"\\begin{{tabularx}}{{\\textwidth}}{{{cols}}}"
			env_out = "\\end{tabularx}"
		else:
			env_in = f"\\begin{{tabular}}{{{cols}}}"
			env_out = "\\end{tabular}"
		out = [env_in, "\\hline"]
		out.append("\\rowcolor{tabColorHdr_085}\n    " + " & ".join(cab) + " \\\\ \\hline")
		for f in filas:
			out.append("\\rowcolor{tabColor}" + " & ".join(f) + " \\\\ \\hline")
		out.append(env_out)
		return "\n".join(out)

	_tab_lineas = md_texto.split('\n')
	_tab_nuevas = []
	_tab_i = 0
	while _tab_i < len(_tab_lineas):
		_l = _tab_lineas[_tab_i]
		if RE_TAB.match(_l) and _tab_i + 1 < len(_tab_lineas) and RE_SEP.match(_tab_lineas[_tab_i + 1]):
			_cab = _split_filas(_l)
			_tab_i += 2
			_filas = []
			while _tab_i < len(_tab_lineas) and RE_TAB.match(_tab_lineas[_tab_i]) and not RE_SEP.match(_tab_lineas[_tab_i]):
				_filas.append(_split_filas(_tab_lineas[_tab_i]))
				_tab_i += 1
			_cap = ""
			_tab_size = ""
			_tab_cols = ""
			## linea previa inmediata: directiva <!-- tabla: c c X p{5cm} -->
			## (el contenido entero es la spec de columnas, tal cual se escribe)
			## y/o caption **bold**.
			_k = len(_tab_nuevas) - 1
			while _k >= 0 and _tab_nuevas[_k].strip() == "":
				_k -= 1
			_m = RE_TAB_DIR.match(_tab_nuevas[_k]) if _k >= 0 else None
			if _m:
				_tab_cols = _m.group(1).strip()   ## contenido entero = spec de columnas
				del _tab_nuevas[_k:]
				_k = len(_tab_nuevas) - 1
				while _k >= 0 and _tab_nuevas[_k].strip() == "":
					_k -= 1
			if _k >= 0 and RE_CAP_BOLD.match(_tab_nuevas[_k]):
				_cap = _celda_tex(RE_CAP_BOLD.match(_tab_nuevas[_k]).group(1))
				del _tab_nuevas[_k:]
			_tab_nuevas.append(
				f'<latex_table cap="{_cap}" lbl="" size="{_tab_size}" cols="{_tab_cols}">\n'
				f'{_cuerpo_tabula(_cab, _filas, _tab_cols)}\n'
				f'</latex_table>'
			)
			continue
		_tab_nuevas.append(_l)
		_tab_i += 1
	md_texto = '\n'.join(_tab_nuevas)
	pattern_tab = r'<latex_table\s+cap=["\'](.*?)["\']\s+lbl=["\'](.*?)["\']\s+size=["\'](.*?)["\']\s+cols=["\'](.*?)["\']\s*>(.*?)</latex_table>'
	def table_sub(match):
		caption_text = match.group(1).strip()
		label_text = match.group(2).strip()
		size_text = match.group(3).strip()
		tabla_interna = match.group(5).strip('\n\r')
		tabla_limpia = tabla_interna.replace(r'\begin{center}', '').replace(r'\end{center}', '')
		caption_ln = f"\\caption{{{caption_text}}}\n" if caption_text else ""
		label_ln = f"\\label{{{label_text}}}\n" if label_text else ""
		size_ln = f"\\{size_text}\n" if size_text in ("footnotesize", "small", "scriptsize") else ""
		latex_table_str = (
			f"\\begin{{table}}[H]\n"
			f"\\centering\n"
			f"{size_ln}"
			f"{tabla_limpia}\n"
			f"{caption_ln}"
			f"{label_ln}"
			f"\\end{{table}}"
		)
		class FakeMatch:
			def __init__(self, val): self.val = val
			def group(self, num): return self.val
		return placeholder(FakeMatch(latex_table_str))
	md_texto = re.sub(pattern_tab, table_sub, md_texto, flags=re.DOTALL)

	# ========================================================================
	# IMAGENES MARKDOWN:  ![alt](ruta)  =>  figure[H] + \includegraphics.
	# Mismo metodo que las tablas: directiva <!-- ... --> en la linea previa
	# inmediata (<!-- image: N -->) y linea adyacente consumida como caption.
	# -- Ruta por defecto: se intenta la ruta tal cual (relativa al notebook)
	#    y luego bajo img/ (directorio por defecto). Si no existe => error.
	# -- Directiva <!-- image: ESCALA --> en la linea previa inmediata fija la
	#    escala (1 = 100% => 0.85\textwidth, 0.5 = 50%, 0.25 = 25%). Sin
	#    directiva (o vacia) => escala 1.
	# -- Caption: si la linea SIGUIENTE inmediata es una linea *cursiva* pura
	#    (*leyenda*), esa linea pasa a ser el \caption (y se quita del cuerpo).
	#    Si no hay, el caption = texto alternativo del markdown (puede ser '').
	# Se protege con placeholder ANTES de los escapes globales de '%' y '_'.
	RE_MD_IMG  = re.compile(r'^\s*!\[([^\]]*)\]\(([^)]*)\)\s*$')
	RE_IMG_DIR = re.compile(r'^\s*<!--\s*image\s*:\s*([^>]*?)\s*-->')
	RE_CAP_IT  = re.compile(r'^\s*\*([^*]+)\*\s*$')   ## linea *cursiva* pura

	def _esc_img_caption(s):
		## Escape minimo para \caption: chars que rompen el modo texto.
		return (s.replace('&', '\\&').replace('%', '\\%')
		         .replace('#', '\\#').replace('_', '\\_'))

	def _resolver_img_md(ruta):
		## Intenta la ruta tal cual (relativa al notebook) y luego bajo img/.
		base = os.getcwd()
		cands = ([ruta] if os.path.isabs(ruta)
		         else [os.path.join(base, ruta), os.path.join(base, "img", ruta)])
		for c in cands:
			if os.path.isfile(c):
				return c
		return None

	_img_lineas = md_texto.split('\n')
	_img_nuevas = []
	_img_i = 0
	_in_code = False   ## no convertir '![...]' que este dentro de un <code>
	while _img_i < len(_img_lineas):
		_l = _img_lineas[_img_i]
		if _l.lstrip().startswith('<code'):
			_in_code = True
		_m = None if _in_code else RE_MD_IMG.match(_l)
		if _m:
			_alt = _m.group(1).strip()
			_ruta = _m.group(2).strip()
			if _ruta and ' ' in _ruta:
				_ruta = _ruta.split()[0]   ## descarta el "title" opcional del md
			if not _ruta:
				raise ValueError(f"Imagen sin ruta en esta linea: {_l.strip()}")
			## escala: directiva <!-- image: N --> en la linea previa inmediata
			_escala = 1.0
			_k = len(_img_nuevas) - 1
			while _k >= 0 and _img_nuevas[_k].strip() == "":
				_k -= 1
			if _k >= 0:
				_md = RE_IMG_DIR.match(_img_nuevas[_k])
				if _md:
					_tok = _md.group(1).strip()
					try:
						_escala = float(_tok) if _tok else 1.0
					except ValueError:
						raise ValueError(
							f"<!-- image: {_tok} -->: la escala debe ser numerica (ej: 0.5).")
					if _escala <= 0:
						raise ValueError(
							f"<!-- image: {_tok} -->: la escala debe ser > 0.")
					del _img_nuevas[_k:]   ## consume la directiva
			## caption: linea siguiente inmediata pura cursiva, si no el alt
			_sig = _img_lineas[_img_i + 1] if _img_i + 1 < len(_img_lineas) else ""
			_cm = RE_CAP_IT.match(_sig) if _sig else None
			if _cm:
				_caption = _cm.group(1).strip()
				_img_i += 2   ## consume la imagen + la linea de caption
			else:
				_caption = _alt
				_img_i += 1
			## resolver la ruta y armar el figure (path relativo con '../'
			## igual que img(): el .tex principal vive en latex/).
			_abs = _resolver_img_md(_ruta)
			if _abs is None:
				raise FileNotFoundError(
					f"Imagen '{_ruta}' no encontrada. Buscada en: '{_ruta}' e "
					f"'img/{_ruta}' (dir del notebook: {os.getcwd()}).")
			_rel = os.path.relpath(_abs, os.getcwd()).replace(chr(92), '/')
			_width = 0.85 * _escala
			_cap_tex = _esc_img_caption(_caption) if _caption else ""
			_cap_ln = f"\\caption{{{_cap_tex}}}\n" if _cap_tex else ""
			_fig = (
				"\\begin{figure}[H]\n"
				"\\centering\n"
				f"\\includegraphics[width={_width:.10g}\\textwidth]{{../{_rel}}}\n"
				f"{_cap_ln}"
				"\\end{figure}"
			)
			_key = f"MATHBLOCKX{len(math_blocks)}X"
			math_blocks[_key] = _fig
			_img_nuevas.append(_key)
			continue
		_img_nuevas.append(_l)
		if _l.strip() == '</code>':
			_in_code = False
		_img_i += 1
	md_texto = '\n'.join(_img_nuevas)

	# 1. Aislar bloques de código y ecuaciones
	md_texto = re.sub(r'<code([^>]*?)>(.*?)</code>', code_placeholder, md_texto, flags=re.DOTALL)

	# 1b. Ocultar comentarios HTML <!-- ... -->: se quedan en el .md pero no
	#     salen al PDF. Va DESPUES de proteger <code>/<latex> (placeholders) y de
	#     consumir las directivas <!-- image: --> y <!-- tabla: -->, pero ANTES
	#     de los escapes globales (%, _, *) para que el texto de los comentarios
	#     no interfiera. Una linea ocupada SOLO por un comentario se quita entera
	#     (sin dejar linea vacia que sume espaciado); soporta comentarios multilinea.
	def _quitar_comentarios_html(txt):
		out, in_c = [], False
		for ln in txt.split('\n'):
			if in_c:
				end = ln.find('-->')
				if end != -1:
					in_c = False
					resto = ln[end + 3:].strip()
					if resto:
						out.append(resto)
				continue
			start = ln.find('<!--')
			if start == -1:
				out.append(ln)
			else:
				before = ln[:start].rstrip()
				end = ln.find('-->', start)
				if end == -1:
					if before:
						out.append(before)
					in_c = True
				else:
					after = ln[end + 3:].strip()
					pieza = (before + ' ' + after).strip() if (before or after) else ''
					if pieza:
						out.append(pieza)
		return '\n'.join(out)
	md_texto = _quitar_comentarios_html(md_texto)
	## Span `mono`: proteger ANTES de la regla de matematica. Un '$' de script
	## ('$i', 'ca_cnt($bc)') se escaparia mal: la regla \$...\$ empareja '$' que
	## estan en spans distintos o los deja sueltos. El '_' se escapa a mano:
	## dentro del placeholder ya no llega el reemplazo global.
	def _tick_protect(m):
		c = m.group(1).replace('$', '\\$').replace('_', '\\_')
		key = f"MATHBLOCKX{len(math_blocks)}X"
		math_blocks[key] = chr(92) + 'texttt{' + c + '}'
		return key
	md_texto = re.sub(r'`([^`]+)`', _tick_protect, md_texto)
	md_texto = re.sub(r'\$\$.*?\$\$', placeholder, md_texto, flags=re.DOTALL)
	md_texto = re.sub(r'\$.*?\$', placeholder, md_texto)
	## '$' sin pareja (ej: '$i' de scripts TCL en el texto): la regla anterior
	## solo protege pares; los impares quedarian literales y rompen la compilacion
	## ('Missing $ inserted'). Aca se escapan (los placeholders ya no traen '$').
	md_texto = md_texto.replace('$', '\\$')
	
	# 🔥 NUEVA LÍNEA: Proteger comandos de control LaTeX con llaves (ej: \ref{...}, \pageref{...}, \label{...})
	# Esto evita que el reemplazo de guiones bajos rompa los identificadores internos.
	md_texto = re.sub(r'\\[a-zA-Z]+\{[^{}]+\}', placeholder, md_texto)
	## fgrLib_v2: escapar '%' del texto comun. Un '%' libre abre comentario de
	## LaTeX y traga el resto de la linea (llaves sin cerrar => 'Missing }'
	## inserted' en el \end del bloque). Se aplica aqui (placeholder de
	## matematica/codigo/<latex> ya puestos) y ANTES de backticks/titulos,
	## que si no sus '%' quedarian sin escapar al restaurarse al final.
	md_texto = md_texto.replace('%', '\\%')

	# 2. Eliminación de contenido invisible
	md_texto = re.sub(r'(?m)^#*\s*<invisible>.*?</invisible>\s*\n?', '', md_texto, flags=re.DOTALL)

	md_texto = re.sub(r'\\begin{figure}.*?\\end{figure}', placeholder, md_texto, flags=re.DOTALL)


	# 3. Escapar guiones bajos del texto común
	################################################md_texto = md_texto.replace('_', '\\_') 

	# =========================================================================
	# 🚨 NUEVO ORDEN: PROCESAR ENTORNOS DE TEXTO BÁSICOS ANTES QUE LOS TÍTULOS
	# =========================================================================
	md_texto = re.sub(r'<b>(.*?)</b>', r'\\textbf{\1}', md_texto, flags=re.DOTALL)
	md_texto = re.sub(r'\*\*(.*?)\*\*', r'\\textbf{\1}', md_texto)
	md_texto = re.sub(r'`(.*?)`', r'\\texttt{\1}', md_texto)
	md_texto = re.sub(r'\*(.*?)\*', r'\\textit{\1}', md_texto) 

	# 4. Procesamiento de etiquetas HTML de formato
	for _ in range(3):
		md_texto = re.sub(r'<blocknote>(.*?)</blocknote>', r'\\begin{quote}\n\\color{gray}\n\1\n\\end{quote}', md_texto, flags=re.DOTALL)
		md_texto = re.sub(r'<color\s+name=["\'](.*?)["\']>(.*?)</color>', r'{\\color{\1}\2}', md_texto, flags=re.DOTALL)
		
		def font_sub(match):
			tipo = match.group(1).strip().lower()
			contenido = match.group(2)
			fuentes = {'tt': 'texttt', 'sf': 'textsf', 'rm': 'textrm', 'sc': 'textsc'}
			comando = fuentes.get(tipo, 'texttt')
			return f"\\{comando}{{{contenido}}}"
		md_texto = re.sub(r'<font\s+name=["\'](.*?)["\']>(.*?)</font>', font_sub, md_texto, flags=re.DOTALL)

	def anchor_sub(match):
		url_real = match.group(1).strip()
		texto_visible = match.group(2)
		latex_href = f"\\href{{{url_real}}}{{{texto_visible}}}"
		
		class FakeMatch:
			def __init__(self, val): self.val = val
			def group(self, num): return self.val
		return placeholder(FakeMatch(latex_href))

	md_texto = re.sub(r'<a\s+href=["\'](.*?)["\']\s*>(.*?)</a>', anchor_sub, md_texto, flags=re.DOTALL)

	# =========================================================================
	# TÍTULOS PROTEGIDOS
	# =========================================================================
	md_texto = re.sub(r'^####\s+<center>\s*(.*?)\s*</center>$', lambda m: proteger_titulo(fr'\leavevmode{{\centering \normalsize {m.group(1)}\par}}\vspace*{{{ESP_CENTER_H4}}}'), md_texto, flags=re.M)
	md_texto = re.sub(r'^###\s+<center>\s*(.*?)\s*</center>$', lambda m: proteger_titulo(fr'\leavevmode{{\centering \large {m.group(1)}\par}}\vspace*{{{ESP_CENTER_H3}}}'), md_texto, flags=re.M)
	md_texto = re.sub(r'^##\s+<center>\s*(.*?)\s*</center>$', lambda m: proteger_titulo(fr'\leavevmode{{\centering \Large {m.group(1)}\par}}\vspace*{{{ESP_CENTER_H2}}}'), md_texto, flags=re.M)
	md_texto = re.sub(r'^#\s+<center>\s*(.*?)\s*</center>$', lambda m: proteger_titulo(fr'\leavevmode{{\centering \LARGE {m.group(1)}\par}}\vspace*{{{ESP_CENTER_H1}}}'), md_texto, flags=re.M)

	md_texto = re.sub(r'^####\s+(.+)$', lambda m: proteger_titulo(fr'\vspace*{{{ESP_PRE_H4}}}\noindent{{\normalsize {m.group(1)}\par}}\vspace*{{{ESP_LEFT_H4}}}'), md_texto, flags=re.M)
	md_texto = re.sub(r'^###\s+(.+)$',  lambda m: proteger_titulo(fr'\vspace*{{{ESP_PRE_H3}}}\noindent{{\large {m.group(1)}\par}}\vspace*{{{ESP_LEFT_H3}}}'), md_texto, flags=re.M)
	md_texto = re.sub(r'^##\s+(.+)$',   lambda m: proteger_titulo(fr'\vspace*{{{ESP_PRE_H2}}}\noindent{{\Large {m.group(1)}\par}}\vspace*{{{ESP_LEFT_H2}}}'), md_texto, flags=re.M)
	md_texto = re.sub(r'^#\s+(.+)$',    lambda m: proteger_titulo(fr'\vspace*{{{ESP_PRE_H1}}}\noindent{{\LARGE {m.group(1)}\par}}\vspace*{{{ESP_LEFT_H1}}}'), md_texto, flags=re.M)

	# 5. Estilos y bloques restantes
	md_texto = re.sub(r'<center>(.*?)</center>', fr'{{\\centering \1\\par}}\vspace*{{{ESP_CENTER_GENERIC}}}', md_texto, flags=re.DOTALL)

	pattern_merge = r'</answer>\s*<answer>'
	while re.search(pattern_merge, md_texto, flags=re.DOTALL):
		md_texto = re.sub(pattern_merge, '\n', md_texto, flags=re.DOTALL)

	md_texto = re.sub(r'<answer>(.*?)</answer>', r'\\begin{answer}\n\1\n\\end{answer}', md_texto, flags=re.DOTALL)

	md_texto = md_texto.replace('&nbsp;', '~')
	md_texto = md_texto.replace('&ensp;', '\\quad ')   
	md_texto = md_texto.replace('&emsp;', '\\qquad ')  

	# Saltos de línea y reglas
	md_texto = re.sub(r'^\s*</?br\s*/?>\s*$', fr'~\\par\\vspace*{{{ESP_BREAK}}}', md_texto, flags=re.M | re.IGNORECASE)
	md_texto = re.sub(r'</?br\s*/?>', r'\\\\ ', md_texto, flags=re.IGNORECASE)
	md_texto = re.sub(r'^---\s*$', r'\\hrule\n\\vspace{0.4cm}', md_texto, flags=re.M)

	# Listas (bullets y numeradas): se resuelve linea a linea, como un visor
	# de markdown clasifica cada linea por su prefijo. Sin sentinels ni
	# envoltorios por regex a texto completo.
	def _conv_listas(txt):
		BS = chr(92)  # backslash literal, sin ambiguedad de escapes
		pat_num = re.compile(r'^\s*(\d+)\.\s+(\S.*)$')
		pat_bul = re.compile(r'^\s*[*\-]\s+(.*)$')
		lineas = txt.split("\n")
		out = []
		modo = None  # "num" | "bul" | None
		def cerrar():
			nonlocal modo
			if modo == "num":
				out.append(BS + "end{enumerate}")
			elif modo == "bul":
				out.append(BS + "end{itemize}")
			modo = None
		for ln in lineas:
			mn = pat_num.match(ln)
			mb = pat_bul.match(ln)
			if mn:
				if modo != "num":
					cerrar()
					out.append(BS + "begin{enumerate}")
					out.append(BS + "setcounter{enumi}{" + str(int(mn.group(1)) - 1) + "}")
					modo = "num"
				out.append(BS + "item " + mn.group(2))
			elif mb:
				if modo != "bul":
					cerrar()
					out.append(BS + "begin{itemize}")
					modo = "bul"
				out.append(BS + "item " + mb.group(1))
			else:
				cerrar()
				out.append(ln)
		cerrar()
		return "\n".join(out)
	md_texto = _conv_listas(md_texto)
	md_texto = re.sub(r'\\ref\{[^{}]+\}', placeholder, md_texto)
	md_texto = md_texto.replace('_', '\\_') 

	# Restauración final de placeholders
	for _ in range(2):
		for key, original_content in math_blocks.items():
			md_texto = md_texto.replace(key, original_content)
		
	return md_texto




def generar_indice_informe(ruta_latex=None, nombre_indice="contenido.tex"):
	"""Genera ipynb.out/contenido.tex: un \\input por bloque, ordenado por
	contador (== orden de ejecucion del notebook). El .tex principal solo hace
	\\input de este indice: el notebook es la unica fuente del PDF."""
	base_dir = os.getcwd()
	carpeta_out = os.path.abspath(os.path.join(base_dir, "ipynb.out"))
	if not os.path.isdir(carpeta_out):
		raise FileNotFoundError("No existe ipynb.out/: el notebook debio ejecutarse antes de compilar.")
	## Bloques = los archivos NNNN_nombre.tex que escribieron out()/img().
	patron_bloque = re.compile(r"^(\d{4})_[A-Za-z0-9_.\-]+\.tex$")
	bloques = []
	for nombre in os.listdir(carpeta_out):
		m = patron_bloque.match(nombre)
		if m:
			bloques.append((int(m.group(1)), nombre))
	bloques.sort()   ## contador unico por ejecucion => orden de las llamadas.
	if ruta_latex is None:
		ruta_latex = os.path.join(base_dir, "latex")
	dir_rel = os.path.relpath(carpeta_out, ruta_latex).replace(os.sep, "/")
	lineas = [f"\\input{{{dir_rel}/{nombre}}}" for _, nombre in bloques]
	with open(os.path.join(carpeta_out, nombre_indice), "w", encoding="utf-8", newline="\n") as f:
		f.write("\n".join(lineas) + "\n")
	print(f"☑ Indice generado: ipynb.out/{nombre_indice} ({len(lineas)} bloques).", flush=True)
	return len(lineas)


#===============================================================================
#===============================================================================

def _leer_linea_archivo(archivo, linea, dir_base):
	"""
	Retorna el contenido de la 'linea' del 'archivo' si se puede resolver en disco
	(acepta rutas relativas al dir de compilacion o al cwd). Sirve para mostrar
	al usuario el fragmento exacto que esta causando el error de LaTeX.
	"""
	if not archivo or not linea:
		return None
	candidatos = [os.path.normpath(archivo)]
	if not os.path.isabs(archivo):
		candidatos.append(os.path.normpath(os.path.join(dir_base, archivo)))
		candidatos.append(os.path.normpath(os.path.join(os.getcwd(), archivo)))
	for ruta in candidatos:
		try:
			if os.path.isfile(ruta):
				with open(ruta, "r", encoding="utf-8") as f:
					todas = f.readlines()
				if 1 <= int(linea) <= len(todas):
					contenido = todas[int(linea) - 1].rstrip()
					return contenido[:160] + ("..." if len(contenido) > 160 else "")
		except (OSError, ValueError):
			continue
	return None


def _extraer_errores_latex(stdout):
	"""
	Extrae del output de latexmk/pdflatex los errores (archivo, linea, mensaje),
	para los dos formatos que emite pdflatex:
	  - Con -file-line-error : "../ipynb.out/0011_answer_0002.tex:4: Missing $ inserted."
	  - Clasico (nonstopmode): "! Missing $ inserted."
	"""
	patron_fle = re.compile(r'^(?P<archivo>[^\s:()]+?\.(?:tex|sty|cls)):(?P<linea>\d+):\s+(?P<msg>.+)$')
	errores = []
	for linea in (stdout or "").splitlines():
		limpia = linea.strip()
		m = patron_fle.match(limpia)
		if m:
			errores.append((m.group("archivo"), m.group("linea"), m.group("msg")))
		elif limpia.startswith("!"):
			errores.append((None, None, limpia))
	return errores


def _reportar_errores_latex(stdout, stderr, ruta_tex_absoluta):
	"""
	Muestra un reporte util de por que LaTeX no compilo:
	  - Errores concretos: archivo:linea + mensaje del compilador.
	  - El contenido real de la linea incriminada (se lee el .tex generado).
	"""
	MAX_ERRORES = 8
	dir_tex = os.path.dirname(ruta_tex_absoluta)
	
	print("", flush=True)
	print("❌ Error de compilación en LaTeX:", flush=True)
	
	errores = _extraer_errores_latex(stdout)
	vistos = set()
	n = 0
	for archivo, linea, mensaje in errores:
		contenido = _leer_linea_archivo(archivo, linea, dir_tex)
		if contenido:
			clave = (archivo, linea)
		else:
			clave = (archivo, linea, mensaje)
		if clave in vistos:
			continue
		vistos.add(clave)
		if n >= MAX_ERRORES:
			break
		n += 1
		donde = f"[{archivo}:{linea}]" if archivo else "[sin archivo/linea]"
		print(f"  • {donde} — {mensaje}", flush=True)
		if contenido:
					print(f"    {contenido}", flush=True)
	
	if n == 0:
		## Sin lineas de error reconocibles: mostrar el final del output para no perder nada.
		for linea in (stdout or "").splitlines()[-15:]:
			if linea.strip():
				print(f"         {linea.strip()}", flush=True)
		for linea in (stderr or "").splitlines()[-10:]:
			if linea.strip():
				print(f"         {linea.strip()}", flush=True)


#===============================================================================
#===============================================================================

def compilar_pdf_automatico(archivo_principal="tp.tex", clean=True):

	"""Compila el .tex principal a PDF de forma segura y sin colgarse.
	   Retorna True si el PDF se genero, False si la compilacion fallo
	   (en cuyo caso se muestra un reporte de errores con archivo/linea/mensaje)."""
	if not os.path.exists(archivo_principal):
		print(f"⚠ No se encontró el archivo '{archivo_principal}' para compilar.")
		return False

	# Verificar si latexmk está instalado en el PATH del sistema
	if not shutil.which("latexmk"):
		print("❌ Error: 'latexmk' no está instalado o no se encuentra en el PATH de Windows.")
		return False

	# 1. Separar el directorio y el nombre del archivo para fijar la ruta relativa
	dir_trabajo = os.path.dirname(archivo_principal)
	nombre_base = os.path.basename(archivo_principal)
	cwd_destino = dir_trabajo if dir_trabajo else None

	print(f"⛭ Compilando '{archivo_principal}' con latexmk...")
	try:
		# Ejecuta el comando de compilación con latexmk de forma controlada
		resultado = subprocess.run(
			["latexmk", "-g", "-synctex=0", "-interaction=nonstopmode", "-file-line-error", "-pdf", nombre_base],
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			text=True,
			encoding="utf-8",      ## El output trae bytes ajenos a cp1252.
			errors="replace",      ## ...que crasheaban el decode y 'colgaban' la pasada.
			cwd=cwd_destino,
			timeout=30
		)

		# Filtrar advertencias rastreando el archivo de origen
		advertencias = []
		archivo_actual = nombre_base
		
		if resultado.stdout:
			for linea in resultado.stdout.splitlines():
				linea_clean = linea.strip()
				
				# Detectar cuándo LaTeX abre un archivo nuevo
				if "(" in linea_clean and ".tex" in linea_clean:
					for palabra in linea_clean.split():
						if "(" in palabra and ".tex" in palabra:
							# Limpiar los caracteres de apertura y cierre de LaTeX
							nom = palabra.replace("(", "").replace(")", "")
							# Extraer solo el nombre del archivo final de forma segura
							archivo_actual = os.path.basename(nom)

				# Capturar las advertencias y asociarlas a su archivo correspondiente
				if "warning" in linea_clean.lower() or "overfull" in linea_clean.lower() or "underfull" in linea_clean.lower():
					mensaje = f"[{archivo_actual}] {linea_clean}"
					if mensaje not in advertencias:
						advertencias.append(mensaje)
		
		# Desplegar resultado sintético detallado con archivos
		if advertencias:
			print(f"⚠ Se encontraron {len(advertencias)} advertencias en la compilación:")
			for adv in advertencias:
				print(f"  • {adv}")
		else:
			print("Advertencias de compilación = 0")

		if resultado.returncode == 0:

			print("✅ PDF generado y actualizado ok.")

			if clean==True:

				# ESTRATEGIA DE LIMPIEZA: Solo si la compilación fue exitosa
				ruta_ipynb_out = os.path.abspath(os.path.join(os.getcwd(), "ipynb.out"))
				if os.path.exists(ruta_ipynb_out):
					shutil.rmtree(ruta_ipynb_out)
					print("➔ Carpeta ipynb.out eliminada tras compilar LaTeX  ok.", flush=True)

				# 2. Eliminar carpeta latex/tmp (NUEVO)
				ruta_latex_tmp = os.path.abspath(os.path.join(os.getcwd(), "latex", "tmp"))
				if os.path.exists(ruta_latex_tmp):
					shutil.rmtree(ruta_latex_tmp)
					print("➔ Archivos /latex/tmp/ eliminados tras compilar LaTeX ok.", flush=True)

			else:
				print("⚠ [clean = 0] Archivos auxiliares no eliminados.")

			return True

		else:
			## Reporte util: que archivo, que linea, que mensaje, y donde corregir.
			_reportar_errores_latex(resultado.stdout, resultado.stderr, archivo_principal)
			return False
			
	except subprocess.TimeoutExpired:
		print("❌ La compilación tardó demasiado y fue interrumpida de forma segura para evitar cuelgues.")
		return False
	except Exception as e:
		print(f"❌ Ocurrió un error inesperado al lanzar pdflatex: {e}")
		return False


#===============================================================================
# Para armar todo desde un script usando la consola
#===============================================================================




def procesar_y_compilar_informe(nombre_notebook, texFile, clean): 
	## fgrLib_v2: no dejar que el charset de la consola (cp1252 en Windows) crashee los prints.
	for _stream in (sys.stdout, sys.stderr):
		try:
			_stream.reconfigure(errors="replace")
		except Exception:
			pass
	# SILENCIAR ADVERTENCIA DE ZMQ: Oculta el cartel molesto del bucle de eventos asíncronos en Windows 
	warnings.filterwarnings("ignore", category=RuntimeWarning, message=".*Proactor event loop.*") 

	base_dir = os.getcwd() 

	# LIMPIEZA PREVENTIVA AL INICIO: borra fantasmas de corridas anteriores.
	ruta_ipynb_out = os.path.abspath(os.path.join(base_dir, "ipynb.out"))
	if os.path.exists(ruta_ipynb_out):
		shutil.rmtree(ruta_ipynb_out)
		print("♻ Limpieza inicial: ipynb.out eliminada.", flush=True)

	# Borrar la carpeta latex/tmp vieja si existe
	ruta_latex_tmp = os.path.abspath(os.path.join(base_dir, "latex", "tmp"))
	if os.path.exists(ruta_latex_tmp):
		shutil.rmtree(ruta_latex_tmp)
		print("♻ Limpieza inicial: Archivos auxiliares de LaTeX (tmp) eliminados.", flush=True)

	# Convertir la ruta del .tex a RUTA ABSOLUTA para evitar bloqueos de Windows 
	ruta_tex_absoluta = os.path.abspath(os.path.join(base_dir, "latex", texFile)) 

	print(f"⛭ Ejecutando Notebook: {nombre_notebook}...", flush=True) 
	try: 
		with open(nombre_notebook, "r", encoding="utf-8") as f: 
			nb = nbformat.read(f, as_version=4) 
		# >>> fgrLib_v2: inyectar celda de setup (sys.path + import de Informe).
		## Se quita despues de ejecutar para que no quede guardada en el notebook.
		celda_setup = nbformat.v4.new_code_cell(source=(
			"import sys as _sys_fgrv2\n"
			f"_sys_fgrv2.path.insert(0, {LIB_DIR!r})\n"
			"from fgrLib_v2 import Informe\n"
		))
		nb.cells.insert(0, celda_setup)
			
		ep = ExecutePreprocessor(timeout=10, kernel_name="python3") 
		ep.preprocess(nb, {'metadata': {'path': base_dir}}) 
		# >>> fgrLib_v2: quitar la celda de setup (no debe quedar en el notebook).
		nb.cells.pop(0)
		
		with open(nombre_notebook, "w", encoding="utf-8") as f: 
			nbformat.write(nb, f) 
		print("☑ Ejecución celdas ok. Output saved.", flush=True) 
	except CellExecutionError as e: 
		print("\n❌ EL NOTEBOOK SE DETUVO PORQUE UNA CELDA TARDÓ DEMASIADO O FALLÓ:", flush=True)
		print(e, flush=True)
		sys.exit(1) 
	except Exception as e: 
		print(f"❌ Error general en la preparación: {e}", flush=True)
		sys.exit(1) 
		
	## El notebook ya dejo en ipynb.out los bloques en LaTeX final, en el
	## orden de las llamadas. Solo queda armar el indice que el .tex principal
	## va a \input (no hay extraccion, agrupacion ni merge: el notebook ES
	## el documento).
	print("Generando indice de bloques (ipynb.out/contenido.tex)...", flush=True) 
	generar_indice_informe(ruta_latex=os.path.join(base_dir, "latex")) 

	print("⛭ Compilando LaTeX...", flush=True) 

	codigo_salida = 0  ## 0 = compilo ok | 1 = la compilacion de LaTeX fallo.
	## Doble pasada por el paquete "lastpage" (total de paginas en el pie).
	print("⛭ Pasada 1/2...", flush = True)
	if compilar_pdf_automatico(ruta_tex_absoluta, 0):
		print("⛭ Pasada 2/2...", flush = True)
		if not compilar_pdf_automatico(ruta_tex_absoluta, clean):
			codigo_salida = 1
	else:
		print("⛭ La pasada 1/2 fallo: se omite la pasada 2/2 (ver el reporte de errores arriba).", flush = True)
		codigo_salida = 1

	# Salida limpia saltandose los cuelgues de hilos ocultos de Python
	os._exit(codigo_salida)
