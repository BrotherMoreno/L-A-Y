# Entrenar la IA propia de LAY

LAY tiene **tres cerebros propios**. Los tres corren en tu PC, sin pagar nada:

| Cerebro | Qué hace | Cómo aprende | RAM |
|---|---|---|---|
| **Núcleo** | Entiende órdenes ("pon…", "abre…", "inspecciona…") y elige la herramienta | Solo, con tus frases y tus correcciones; se re-entrena en segundo plano | ~45 MB |
| **Conversa** | Charla: responde lo que ya sabe sin cargar ningún modelo | Lo que le enseñas, tu personalidad y cada respuesta buena de la IA grande | ~15 MB |
| **LAY-LM** | Tu propio modelo de lenguaje: conversa y usa herramientas | Ajuste fino en Google Colab con TUS datos; los pesos son tuyos | ~400 MB (0,5B) |

**Modos** (Configuración → 🧠 Mi IA):

- **Híbrido** (recomendado): primero responden los cerebros de LAY. Si no saben, entra la otra IA (Ollama, Gemini…), y LAY aprende de esa respuesta para la próxima. Lo difícil va directo al modelo grande.
- **Solo mi IA**: nada externo. Responden Núcleo y Conversa, más LAY-LM si ya lo importaste.

> Con el uso, LAY carga cada vez menos el modelo grande: lo que la IA grande ya respondió bien, Conversa lo contesta sola. Así también baja el consumo de RAM.

---

## 1. Enseñarle en el día a día (sin hacer nada especial)

- **Órdenes:** si el Núcleo no entendió y la IA grande lo resolvió, LAY guarda tu frase. Cada 5 frases nuevas se re-entrena sola.
- **Respuestas:** "cuando te pregunte **X**, responde **Y**". Funciona al instante y manda sobre todo lo demás.
- **Atajos:** "cuando diga **modo obra**, abre Revit y luego abre Excel".
- **Correcciones en el chat** (tecla **T**), con el menú **corregir…** debajo de cada respuesta:
  - elige la intención correcta si entendió otra cosa;
  - o **👎 respuesta mala: olvídala** si respondió mal.

## 2. Crear tu modelo LAY-LM (unos 20 minutos, gratis)

Tu laptop no tiene GPU, así que el entrenamiento se hace en una GPU gratuita de Google. El modelo resultante corre en tu PC.

1. **Exportar:** Configuración → 🧠 Mi IA → **1) Exportar mis datos**. También puedes decir "prepara mis datos de entrenamiento".
   - LAY arma `Documentos\LAY_entrenamiento\` con:
     - `lay_dataset.jsonl`: tus órdenes con la herramienta correcta, tus frases, tus respuestas enseñadas y los chats que salieron bien;
     - `lay_dataset.zip`: lo mismo comprimido, para subirlo;
     - `LAY_LM_Colab.ipynb`: el cuaderno de entrenamiento;
     - `LEEME.txt`: los pasos.
   - **Tamaño:**
     - **0,5B**: liviano, unos 400 MB de RAM. Ideal con 8 GB.
     - **1,5B**: más listo, alrededor de 1 GB de RAM.
2. **Entrenar en Colab:**
   1. Entra a **colab.research.google.com** con tu cuenta de Google.
   2. **Archivo → Subir cuaderno →** `LAY_LM_Colab.ipynb`.
   3. **Entorno de ejecución → Cambiar tipo de entorno → GPU T4 → Guardar.**
   4. **Entorno de ejecución → Ejecutar todo.** Cuando lo pida, sube `lay_dataset.zip`.
   5. Espera unos 10 a 20 minutos. El paso 5 del cuaderno te muestra cómo responde antes de descargar.
   6. Se descarga `lay-propio.gguf`.
3. **Importar:** Configuración → 🧠 Mi IA → pega la ruta del `.gguf` → **Importar**. LAY lo registra en Ollama como **lay-propio** y empieza a usarlo.
4. **Repetir:** cada semana o cada mes, o cuando LAY haya aprendido bastante. Exporta e importa de nuevo y tu modelo mejora contigo.

**Qué pasa por dentro:** se toma **Qwen 2.5** (0,5B o 1,5B), un modelo abierto con buen español y que sabe usar herramientas. Se le hace un ajuste fino con **LoRA** usando **Unsloth**: solo se entrenan unos pocos pesos extra, por eso basta la GPU gratuita. Solo aprende de las respuestas de LAY, no de tus frases. Al final se exporta a **GGUF q4_k_m**, el formato de Ollama. Las herramientas van en el mismo formato `<tool_call>` que LAY ya entiende.

## 3. Libros, documentos y fotos

Eso no se "entrena" en el modelo; se le da a leer: **Configuración → 📚 Conocimiento**. LAY busca el fragmento que hace falta y responde citando la fuente. Es más fiable que meter un libro dentro de los pesos de un modelo pequeño.

## 4. Preguntas frecuentes

- **¿Por qué no entrenar un modelo desde cero?** Uno que converse bien requiere miles de horas de GPU y billones de palabras. El ajuste fino logra que el modelo hable y actúe como LAY, con tus datos, en minutos.
- **¿Mis datos salen de mi PC?** Solo cuando tú subes `lay_dataset.zip` a Colab, que corre en tu cuenta de Google. Revisa el `.jsonl` antes si quieres: es texto plano.
- **¿Puedo volver atrás?** Sí. En Configuración → 🧠 Mi IA cambia a **Híbrido**, o borra `lay-propio` en 🦙 Modelos locales.
