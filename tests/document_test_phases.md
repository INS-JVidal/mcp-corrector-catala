# Guia de Programació Asíncrona en JavaScript

## Introducció

Aquest document explica com treballar amb codi asíncron en JavaScript. El callback és un patró fonamental que permet executar funcions després que una operació hagi finalitzat. Quan treballem amb el promise, podem gestionar operacions asíncrones de manera més elegant.

La funció `fetchData` (que és molt important) retorna un promise que es resol quan les dades estan disponibles. Utilitzem el mètode `then()` per processar el resultat i `catch()` per gestionar errors.

## Conceptes Bàsics

### El Event Loop

El event loop és el mecanisme que permet a JavaScript executar operacions de manera no bloquejant. Quan cridem setTimeout(callback, 1000) el navegador registra el callback i continua executant el codi síncron.

Els developers han de comprendre com funciona l'stack i la queue per evitar problemes de rendiment. El browser utilitza el heap per emmagatzemar objectes i el MAX_TIMEOUT_VALUE limita el temps màxim d'espera.

### Promises i Async/Await

Un promise (també conegut com a promesa en català) representa un valor que potser encara no està disponible. L'estat pot ser pending, fulfilled o rejected.

Exemple d'ús amb la variable `userData` i el mètode `getUserById`:

```javascript
// Aquesta funció obté les dades de l'usuari
// Retorna un promis amb la informació
async function getUserById(userId) {
    // Validem que el paràmetre és correcte
    if (!userId) {
        throw new Error("L'identificador és obligatori");
    }

    const resposta = await fetch(`/api/users/${userId}`);

    // Comprovem si la resposta es correcta
    if (!resposta.ok) {
        // This is an error case, we should handle it properly
        throw new Error("User not found in the databse");
    }

    // Retornem les dades parseades
    return resposta.json();
}
```

## Patrons Avançats

### El Patró Observer

El pattern observer permet notificar múltiples objectes quan es produeix un canvi. Utilitzem addEventListener() per subscriure'ns a events i removeEventListener() per cancel·lar la subscripció.

La interfície (que defineix el contracte) inclou els mètodes subscribe() i unsubscribe(). El publisher manté una llista d'observers i els notifica quan cal.

```python
# Implementació del patró observer en Python
# Aquesta clase gestiona els subscribers
class EventEmitter:
    def __init__(self):
        # Inicialitzem el diccionari de listeners
        self.listeners = {}

    def on(self, event_name, callbak):
        """Registra un nou listener per l'event especificat."""
        # Creem la llista si no existeix
        if event_name not in self.listeners:
            self.listeners[event_name] = []

        # Afegim el callback a la llista
        self.listeners[event_name].append(callbak)

    def emit(self, event_name, data=None):
        """Emet un event i notifica tots els listeners."""
        # Comprovem si hi ha listeners registrats
        if event_name in self.listeners:
            for listener in self.listeners[event_name]:
                # Execute each listener with the provided data
                # This could fail if the listnr is not a function
                listener(data)
```

### Gestió d'Errors

El error handling és crucial en aplicacions asíncrones. Sempre hem d'envoltar el codi amb try/catch per capturar excepcions. El stack trace ens ajuda a identificar l'origen del problema.

Quan treballem amb múltiples promises, podem usar Promise.all() per executar-les en paral·lel o Promise.race() per obtenir el resultat més ràpid. El timeout és especialment útil per evitar que l'aplicació es quedi bloquejada.

```javascript
// Error handling avançat amb retry logic
// El nombre màxim de reintents es configurable
const MAX_RETRIES = 3;
const RETRY_DELAY = 1000;

async function fetchWithRetry(url, opcions = {}) {
    let lastError;

    // Intentem la petició múltiples vegades
    for (let intent = 0; intent < MAX_RETRIES; intent++) {
        try {
            // Fem la petició HTTP
            const resposta = await fetch(url, opcions);

            // Si funciona, retornem el resultat
            if (resposta.ok) {
                return await resposta.json();
            }

            // The server returned an eror, we log it
            console.error(`Attempt ${intent + 1} faild with status ${resposta.status}`);

        } catch (error) {
            // Guardem l'error per si hem de llançar-lo després
            lastError = error;

            // Network error ocurred, waiting before retry
            console.warn(`Reintent ${intent + 1} de ${MAX_RETRIES}`);
        }

        // Esperem abans del següent intent
        await new Promise(resolve => setTimeout(resolve, RETRY_DELAY));
    }

    // Si arribem aquí, tots els intents han fallat
    throw new Error(`La petició ha fallat després de ${MAX_RETRIES} intents: ${lastError.message}`);
}
```

## Bones Pràctiques

### Rendiment i Optimització

El performance és un aspecte crític. Hem d'evitar crear memory leaks tancant els event listeners quan ja no els necessitem. El garbage collector allibera la memòria automàticament, però nosaltres hem de facilitar-li la feina.

Alguns consells importants:

1. Utilitzeu `debounce()` per limitar la freqüència d'execució
2. Implementeu caching amb el patró memoization
3. Eviteu el callback hell utilitzant async/await
4. Monitoritzeu el CPU_USAGE i el MEMORY_LIMIT

### Testing

El unit testing és essencial per garantir la qualitat del codi. Utilitzem frameworks com Jest o Mocha per escriure tests automàtics. El mock és una tècnica que ens permet simular dependències externes.

```typescript
// Test unitari per la funció getUserById
// Utilitzem Jest com a framework de testing
describe('getUserById', () => {
    // Abans de cada test, reiniciem els mocks
    beforeEach(() => {
        jest.clearAllMocks();
    });

    // Test per verificar que retorna les dades correctes
    it('should return user data when user exists', async () => {
        // Preparem el mock de fetch
        const mockResposta = { id: 1, nom: 'Joan' };
        global.fetch = jest.fn().mockResolvedValue({
            ok: true,
            json: () => Promise.resolve(mockResposta)
        });

        // Executem la funció
        const resultat = await getUserById(1);

        // Comprovem que el resultat es correcte
        expect(resultat).toEqual(mockResposta);
        expect(fetch).toHaveBeenCalledWith('/api/users/1');
    });

    // Test per l'error case
    it('shoud throw error when user does not exist', async () => {
        // Mock per simular un error 404
        global.fetch = jest.fn().mockResolvedValue({
            ok: false,
            status: 404
        });

        // Verifiquem que llança l'excepció esperada
        await expect(getUserById(999)).rejects.toThrow();
    });
});
```

## Conclusió

Hem vist els conceptes fonamentals del asynchronous programming en JavaScript. El callback, el promise i el async/await són eines poderoses que ens permeten escriure codi eficient i mantenible.

Recordeu sempre gestionar els errors correctament i utilitzar les eines de debugging disponibles al browser. El console.log() és útil per depurar, però en producció hauríeu d'utilitzar un sistema de logging més robust.

Per més informació, consulteu la documentació oficial de MDN (que és molt completa) i practiqueu amb exemples reals.
