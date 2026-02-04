# Activitat Pràctica: Gestió d'Usuaris amb Base de Dades

**Mòdul:** Accés a Dades amb ADO.NET
**Durada:** 2 hores
**Dificultat:** Mitjana-Alta

---

## Objectius d'Aprenentatge

Al finalitzar aquesta activitat, l'alumne serà capaç de:

1. Implementar operacions CRUD (Create, Read, Update, Delete) utilitzant ADO.NET
2. Gestionar connexions a base de dades amb el patró `using` per evitar memory leaks
3. Aplicar el patró repository per separar la lògica d'accés a dades
4. Utilitzar paràmetres SQL per prevenir atacs d'SQL injection
5. Implementar gestió d'errors amb try/catch i logging adequat

## Arquitectura del Sistema

El següent diagrama mostra l'arquitectura de l'aplicació que desenvolupareu:

```
┌─────────────────────────────────────────────────────────────────┐
│                      CAPA DE PRESENTACIÓ                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────────┐  │
│  │  frmLogin   │  │  frmUsers   │  │  frmUserDetails         │  │
│  │             │  │             │  │                         │  │
│  │  [Login]    │  │  [ListView] │  │  [TextBoxes + Buttons]  │  │
│  └──────┬──────┘  └──────┬──────┘  └────────────┬────────────┘  │
└─────────┼────────────────┼──────────────────────┼───────────────┘
          │                │                      │
          ▼                ▼                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                      CAPA DE NEGOCI                             │
│  ┌──────────────────┐  ┌──────────────────────────────────────┐ │
│  │  AuthService     │  │  UserService                         │ │
│  │  ─────────────   │  │  ────────────                        │ │
│  │  +Login()        │  │  +GetAll() : List<User>              │ │
│  │  +Logout()       │  │  +GetById(id) : User                 │ │
│  │  +ValidateToken()│  │  +Create(user) : bool                │ │
│  └────────┬─────────┘  │  +Update(user) : bool                │ │
│           │            │  +Delete(id) : bool                  │ │
│           │            └──────────────────┬───────────────────┘ │
└───────────┼───────────────────────────────┼─────────────────────┘
            │                               │
            ▼                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                      CAPA D'ACCÉS A DADES                       │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  UserRepository : IUserRepository                        │   │
│  │  ──────────────────────────────────────────────────────  │   │
│  │  - connectionString : string                             │   │
│  │  - logger : ILogger                                      │   │
│  │  ──────────────────────────────────────────────────────  │   │
│  │  +GetAll() : List<User>                                  │   │
│  │  +GetById(id: int) : User?                               │   │
│  │  +Insert(user: User) : int                               │   │
│  │  +Update(user: User) : bool                              │   │
│  │  +Delete(id: int) : bool                                 │   │
│  │  -ExecuteQuery(sql: string, params: SqlParameter[])      │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────────┐
│                      BASE DE DADES                              │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │  SQL Server / SQLite                                       │ │
│  │  ────────────────────                                      │ │
│  │  Tables: Users, Roles, UserRoles, AuditLog                 │ │
│  └────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
```

## Part 1: Model de Dades (15 minuts)

### 1.1 Creació de la Classe User

Creeu la classe `User` amb les propietats necesaries. Fixeu-vos en l'ús de nullable types per gestionar valors opcionals:

```csharp
// Classe que representa un usuari del sistema
// Implementem INotifyPropertyChanged per al data binding
public class User : INotifyPropertyChanged
{
    // Identificador únic de l'usuari (clau primària)
    public int Id { get; set; }

    // Nom d'usuari per al login (obligatori, únic)
    public string Username { get; set; } = string.Empty;

    // Correu electrònic (obligatori, format validat)
    public string Email { get; set; } = string.Empty;

    // Hash de la contrasenya (mai guardem contrasenyes en text pla!)
    public string PasswordHash { get; set; } = string.Empty;

    // Nom complet de l'usuari (opcional)
    public string? FullName { get; set; }

    // Data de creació del registre
    public DateTime CreatedAt { get; set; } = DateTime.UtcNow;

    // Data de l'última modificació (pot ser nul si mai s'ha modificat)
    public DateTime? UpdatedAt { get; set; }

    // Indica si l'usuari està actiu o desactivat
    public bool IsActive { get; set; } = true;

    // Implementació de INotifyPropertyChanged
    public event PropertyChangedEventHandler? PropertyChanged;

    protected virtual void OnPropertyChanged(string propertyName)
    {
        // Notifiquem als subscribers que la propietat ha canviat
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));
    }
}
```

### 1.2 Interfície del Repositori

Definiu la interfície `IUserRepository` seguint el principi de inversió de dependències (DIP):

```csharp
/// <summary>
/// Interface for user data access operations.
/// Follows the Repository pattern to abstract data persistence.
/// </summary>
public interface IUserRepository
{
    /// <summary>
    /// Retrieves all users from the database.
    /// </summary>
    /// <returns>A list of all users, or empty list if none found.</returns>
    Task<List<User>> GetAllAsync();

    /// <summary>
    /// Retrieves a specific user by their unique identifier.
    /// </summary>
    /// <param name="id">The user's unique ID.</param>
    /// <returns>The user if found, null otherwise.</returns>
    Task<User?> GetByIdAsync(int id);

    /// <summary>
    /// Inserts a new user into the database.
    /// </summary>
    /// <param name="user">The user object to insert.</param>
    /// <returns>The generated ID of the new user.</returns>
    /// <exception cref="DuplicateUserException">Thrown when username alredy exists.</exception>
    Task<int> InsertAsync(User user);

    /// <summary>
    /// Updates an existing user's information.
    /// </summary>
    /// <param name="user">The user object with updated values.</param>
    /// <returns>True if update succeded, false if user not found.</returns>
    Task<bool> UpdateAsync(User user);

    /// <summary>
    /// Deletes a user from the database (soft delete recommended).
    /// </summary>
    /// <param name="id">The ID of the user to delete.</param>
    /// <returns>True if deletion succeded, false if user not found.</returns>
    Task<bool> DeleteAsync(int id);
}
```

**Pregunta de reflexió:** Per què utilitzem `Task<T>` en lloc de retornar els valors directament? Quins avantatges ofereix l'asincronía en aplicacions amb accés a base de dades?

## Part 2: Implementació del Repository (45 minuts)

### 2.1 Constructor i Gestió de Connexions

La gestió correcta de les connexions és fonamental per evitar problemes de rendiment i memory leaks. Observeu com utilitzem el patró `using` i dependency injection:

```csharp
// Implementació del repositori d'usuaris amb ADO.NET
// Utilitzem el patró Repository per encapsular l'accés a dades
public class UserRepository : IUserRepository
{
    // Cadena de connexió a la base de dades
    // Mai poseu credencials directament al codi!
    private readonly string _connectionString;

    // Logger per registrar operacions i errors
    private readonly ILogger<UserRepository> _logger;

    // Constructor amb injecció de dependències
    public UserRepository(string connectionString, ILogger<UserRepository> logger)
    {
        // Validem que els paràmetres no siguin nuls
        _connectionString = connectionString
            ?? throw new ArgumentNullException(nameof(connectionString));
        _logger = logger
            ?? throw new ArgumentNullException(nameof(logger));

        // Registrem la inicialització del repositori
        _logger.LogInformation("UserRepository initialized with connection string: {ConnectionString}",
            MaskConnectionString(connectionString));
    }

    // Emmascarar la cadena de connexió per al logging (seguretat)
    private static string MaskConnectionString(string connStr)
    {
        // This method hides sensitive information like passwords
        // from being writen to logs in plain text
        if (string.IsNullOrEmpty(connStr)) return "[empty]";

        // Replace password value with asterisks
        var masked = System.Text.RegularExpressions.Regex.Replace(
            connStr,
            @"(Password|Pwd)\s*=\s*[^;]+",
            "$1=****",
            System.Text.RegularExpressions.RegexOptions.IgnoreCase
        );

        return masked;
    }

    // Mètode auxiliar per crear connexions
    private SqlConnection CreateConnection()
    {
        // Creem una nova connexió amb la cadena configurada
        return new SqlConnection(_connectionString);
    }
}
```

### 2.2 Mètode GetAllAsync

Implementeu el mètode per obtenir tots els usuaris. Presteu atenció als comentaris que expliquen cada pas:

```csharp
public async Task<List<User>> GetAllAsync()
{
    // Llista que contindrà els resultats
    var users = new List<User>();

    // Consulta SQL per obtenir tots els usuaris actius
    // Ordenem per data de creació descendent (més recents primer)
    const string sql = @"
        SELECT Id, Username, Email, PasswordHash, FullName,
               CreatedAt, UpdatedAt, IsActive
        FROM Users
        WHERE IsActive = 1
        ORDER BY CreatedAt DESC";

    try
    {
        // El bloc using garanteix que la connexió es tanca correctament
        // fins i tot si es produeix una excepció
        using var connection = CreateConnection();
        using var command = new SqlCommand(sql, connection);

        // Obrim la connexió de forma asíncrona
        await connection.OpenAsync();

        // Executem la consulta i obtenim el reader
        using var reader = await command.ExecuteReaderAsync();

        // Iterem pels resultats
        while (await reader.ReadAsync())
        {
            // Mapegem cada fila a un objecte User
            var user = MapReaderToUser(reader);
            users.Add(user);
        }

        _logger.LogDebug("Retrieved {Count} users from databse", users.Count);
    }
    catch (SqlException ex)
    {
        // Error de base de dades - el registrem amb detalls
        _logger.LogError(ex, "Database error while retrieving users. Error code: {ErrorCode}",
            ex.Number);
        throw; // Re-llancem per gestionar a capa superior
    }
    catch (Exception ex)
    {
        // Error inesperat - el registrem i rellancem
        _logger.LogError(ex, "Unexpected error while retriving users");
        throw;
    }

    return users;
}

// Mètode privat per mapejar el reader a un objecte User
private static User MapReaderToUser(SqlDataReader reader)
{
    return new User
    {
        Id = reader.GetInt32(reader.GetOrdinal("Id")),
        Username = reader.GetString(reader.GetOrdinal("Username")),
        Email = reader.GetString(reader.GetOrdinal("Email")),
        PasswordHash = reader.GetString(reader.GetOrdinal("PasswordHash")),
        // Gestionem el camp nullable FullName
        FullName = reader.IsDBNull(reader.GetOrdinal("FullName"))
            ? null
            : reader.GetString(reader.GetOrdinal("FullName")),
        CreatedAt = reader.GetDateTime(reader.GetOrdinal("CreatedAt")),
        // Gestionem el camp nullable UpdatedAt
        UpdatedAt = reader.IsDBNull(reader.GetOrdinal("UpdatedAt"))
            ? null
            : reader.GetDateTime(reader.GetOrdinal("UpdatedAt")),
        IsActive = reader.GetBoolean(reader.GetOrdinal("IsActive"))
    };
}
```

### 2.3 Mètode InsertAsync amb Paràmetres

L'ús de paràmetres SQL és **OBLIGATORI** per prevenir SQL injection. Mai concateneu valors directament a les consultes!

```python
# Exemple en Python del que NO s'ha de fer mai
# PERILL: Vulnerable a SQL injection!
def insert_user_INSECURE(username, email):
    # Això és MOLT PERILLÓS - mai ho feu!
    sql = f"INSERT INTO Users (Username, Email) VALUES ('{username}', '{email}')"
    # Un atacant podria passar: username = "'; DROP TABLE Users; --"
    cursor.execute(sql)

# Forma correcta amb paràmetres
def insert_user_secure(username, email):
    # Els paràmetres es gestionen de forma segura pel driver
    sql = "INSERT INTO Users (Username, Email) VALUES (?, ?)"
    cursor.execute(sql, (username, email))
```

Ara la implementació correcta en C#:

```csharp
public async Task<int> InsertAsync(User user)
{
    // Validació dels paràmetres d'entrada
    if (user == null)
        throw new ArgumentNullException(nameof(user));

    if (string.IsNullOrWhiteSpace(user.Username))
        throw new ArgumentException("Username cannot be empty", nameof(user));

    if (string.IsNullOrWhiteSpace(user.Email))
        throw new ArgumentException("Email cannot be emty", nameof(user));

    // SQL amb paràmetres - SEGUR contra SQL injection
    // OUTPUT INSERTED.Id retorna l'ID generat
    const string sql = @"
        INSERT INTO Users (Username, Email, PasswordHash, FullName, CreatedAt, IsActive)
        OUTPUT INSERTED.Id
        VALUES (@Username, @Email, @PasswordHash, @FullName, @CreatedAt, @IsActive)";

    try
    {
        using var connection = CreateConnection();
        using var command = new SqlCommand(sql, connection);

        // Afegim els paràmetres de forma segura
        // El tipus SqlDbType garanteix la conversió correcta
        command.Parameters.Add("@Username", SqlDbType.NVarChar, 50).Value = user.Username;
        command.Parameters.Add("@Email", SqlDbType.NVarChar, 100).Value = user.Email;
        command.Parameters.Add("@PasswordHash", SqlDbType.NVarChar, 256).Value = user.PasswordHash;

        // Per camps nullable, usem DBNull.Value si el valor és null
        command.Parameters.Add("@FullName", SqlDbType.NVarChar, 100).Value =
            (object?)user.FullName ?? DBNull.Value;

        command.Parameters.Add("@CreatedAt", SqlDbType.DateTime2).Value = DateTime.UtcNow;
        command.Parameters.Add("@IsActive", SqlDbType.Bit).Value = user.IsActive;

        await connection.OpenAsync();

        // ExecuteScalarAsync retorna el primer valor del primer registre
        // En aquest cas, l'ID generat pel OUTPUT INSERTED.Id
        var result = await command.ExecuteScalarAsync();
        var newId = Convert.ToInt32(result);

        _logger.LogInformation("Created new user with ID {UserId}: {Username}",
            newId, user.Username);

        return newId;
    }
    catch (SqlException ex) when (ex.Number == 2627 || ex.Number == 2601)
    {
        // Error de clau duplicada (username o email ja existeix)
        _logger.LogWarning("Attempted to create duplicate user: {Username}", user.Username);
        throw new DuplicateUserException($"User with username '{user.Username}' already exists", ex);
    }
    catch (SqlException ex)
    {
        _logger.LogError(ex, "Database error while creating user: {Username}", user.Username);
        throw;
    }
}
```

## Part 3: Proves Unitàries (30 minuts)

### 3.1 Configuració del Projecte de Tests

Creeu un projecte de tests amb les dependències següents:

```xml
<!-- Fitxer .csproj per al projecte de tests -->
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <IsPackable>false</IsPackable>
  </PropertyGroup>

  <ItemGroup>
    <!-- Framework de testing -->
    <PackageReference Include="xunit" Version="2.6.1" />
    <PackageReference Include="xunit.runner.visualstudio" Version="2.5.3" />

    <!-- Llibreria de mocking -->
    <PackageReference Include="Moq" Version="4.20.69" />

    <!-- Base de dades en memòria per a tests -->
    <PackageReference Include="Microsoft.Data.Sqlite" Version="8.0.0" />

    <!-- Assertions més llegibles -->
    <PackageReference Include="FluentAssertions" Version="6.12.0" />
  </ItemGroup>
</Project>
```

### 3.2 Tests del Repository

Escriviu tests per verificar el comportament del `UserRepository`:

```csharp
// Test class for UserRepository
// We use xUnit as the testing framwork
public class UserRepositoryTests : IDisposable
{
    // In-memory database connection for isolated tests
    private readonly SqliteConnection _connection;
    private readonly UserRepository _repository;
    private readonly Mock<ILogger<UserRepository>> _mockLogger;

    public UserRepositoryTests()
    {
        // Setup in-memory SQLite database
        _connection = new SqliteConnection("DataSource=:memory:");
        _connection.Open();

        // Create the Users table for testing
        CreateTestSchema();

        // Create mock logger
        _mockLogger = new Mock<ILogger<UserRepository>>();

        // Create repository instance with test dependencies
        _repository = new UserRepository(
            _connection.ConnectionString,
            _mockLogger.Object
        );
    }

    private void CreateTestSchema()
    {
        // SQL script to create the test schema
        // Note: SQLite syntax differs slightly from SQL Server
        const string createTableSql = @"
            CREATE TABLE Users (
                Id INTEGER PRIMARY KEY AUTOINCREMENT,
                Username TEXT NOT NULL UNIQUE,
                Email TEXT NOT NULL,
                PasswordHash TEXT NOT NULL,
                FullName TEXT,
                CreatedAt TEXT NOT NULL,
                UpdatedAt TEXT,
                IsActive INTEGER NOT NULL DEFAULT 1
            )";

        using var command = _connection.CreateCommand();
        command.CommandText = createTableSql;
        command.ExecuteNonQuery();
    }

    [Fact]
    public async Task GetAllAsync_ReturnsEmptyList_WhenNoUsersExist()
    {
        // Arrange - base de dades buida

        // Act - obtenim tots els usuaris
        var result = await _repository.GetAllAsync();

        // Assert - ha de retornar llista buida, no null
        result.Should().NotBeNull();
        result.Should().BeEmpty();
    }

    [Fact]
    public async Task InsertAsync_ReturnsNewId_WhenUserIsValid()
    {
        // Arrange - preparem un usuari vàlid
        var user = new User
        {
            Username = "testuser",
            Email = "test@example.com",
            PasswordHash = "hashedpassword123"
        };

        // Act - inserim l'usuari
        var newId = await _repository.InsertAsync(user);

        // Assert - l'ID ha de ser major que 0
        newId.Should().BeGreaterThan(0);

        // Verify - comprovem que s'ha inserit correctament
        var insertedUser = await _repository.GetByIdAsync(newId);
        insertedUser.Should().NotBeNull();
        insertedUser!.Username.Should().Be("testuser");
    }

    [Fact]
    public async Task InsertAsync_ThrowsException_WhenUsernameIsDuplicate()
    {
        // Arrange - inserim un usuari
        var user1 = new User
        {
            Username = "duplicateuser",
            Email = "user1@example.com",
            PasswordHash = "hash1"
        };
        await _repository.InsertAsync(user1);

        // Creem un segon usuari amb el mateix username
        var user2 = new User
        {
            Username = "duplicateuser", // Mateix username!
            Email = "user2@example.com",
            PasswordHash = "hash2"
        };

        // Act & Assert - ha de llançar DuplicateUserException
        await Assert.ThrowsAsync<DuplicateUserException>(
            () => _repository.InsertAsync(user2)
        );
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    public async Task InsertAsync_ThrowsArgumentException_WhenUsernameIsInvalid(string? invalidUsername)
    {
        // Arrange - usuari amb username invàlid
        var user = new User
        {
            Username = invalidUsername!,
            Email = "test@example.com",
            PasswordHash = "hash"
        };

        // Act & Assert - ha de llançar ArgumentException
        await Assert.ThrowsAsync<ArgumentException>(
            () => _repository.InsertAsync(user)
        );
    }

    // Alliberem recursos després de cada test
    public void Dispose()
    {
        _connection?.Dispose();
    }
}
```

## Part 4: Exercicis Addicionals

### Exercici 4.1: Implementar UpdateAsync

Implementeu el mètode `UpdateAsync` seguint el patró dels mètodes anteriors. Heu de:

- Validar que l'usuari existeix abans d'actualitzar
- Actualitzar el camp `UpdatedAt` amb la data actual
- Retornar `true` si s'ha actualitzat, `false` si no existia
- Gestionar errors de clau duplicada si es canvia el username

### Exercici 4.2: Afegir Paginació

Modifiqueu `GetAllAsync` per suportar paginació:

```csharp
// Signatura del mètode amb paginació
Task<(List<User> Users, int TotalCount)> GetAllAsync(int page, int pageSize);
```

Haureu d'executar dues consultes:
1. `SELECT COUNT(*) FROM Users WHERE IsActive = 1` per obtenir el total
2. `SELECT ... ORDER BY ... OFFSET @Skip ROWS FETCH NEXT @Take ROWS ONLY` per obtenir la pàgina

### Exercici 4.3: Implementar Cerca

Afegiu un mètode per cercar usuaris per nom o email:

```csharp
// Cerca amb LIKE
Task<List<User>> SearchAsync(string searchTerm);

// La consulta SQL hauria de ser similar a:
// WHERE Username LIKE @Term OR Email LIKE @Term OR FullName LIKE @Term
// Recordeu afegir els % per al LIKE: searchTerm = "%" + term + "%"
```

## Criteris d'Avaluació

| Criteri | Puntuació |
|---------|-----------|
| Implementació correcta de la classe User | 10% |
| Interfície IUserRepository ben definida | 10% |
| Gestió correcta de connexions (using) | 15% |
| Ús de paràmetres SQL (no concatenació) | 20% |
| Gestió d'errors amb logging | 15% |
| Tests unitaris complerts | 20% |
| Qualitat del codi i comentaris | 10% |

## Recursos Addicionals

- Documentació oficial d'ADO.NET: https://docs.microsoft.com/dotnet/framework/data/adonet/
- Patró Repository: https://martinfowler.com/eaaCatalog/repository.html
- xUnit Testing Framework: https://xunit.net/
- FluentAssertions: https://fluentassertions.com/

## Lliurament

Heu de lliurar un fitxer ZIP amb:

1. Projecte complet amb totes les classes implementades
2. Projecte de tests amb mínim 10 tests
3. Script SQL per crear la base de dades
4. Document explicatiu amb captures de pantalla dels tests passant

**Data límit:** Divendres 15 de març a les 23:59h

---

*Nota: Aquest document s'ha creat amb finalitats educatives. El codi proporcionat és funcional però pot requerir adaptacions per a entorns de producció.*
