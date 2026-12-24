# Java primer for this project

This guide assumes you know Python and no Java. It covers only what you need to read the sample project and explain TestScope. TestScope itself contains no Java: Java is the language of the projects it analyses.

## 1. From source to running program

When you run a `.py` file, Python compiles it to bytecode automatically. In Java, compiling is normally a separate step that writes `.class` files:

```text
Discount.java  --compile (javac)-->  Discount.class  --run-->  JVM (Java Virtual Machine)
 source text                          compiled bytecode          the program that executes it
```

- **JDK**: the full Java kit (compiler plus runtime). **JVM**: the process that runs the bytecode, started with the `java` command.
- One source file can produce several class files. Nested classes get a `$` in the name, for example `OrderTest$WhenEmpty.class`.
- **TestScope fingerprints the `.class` files, not the source.** Reformatting that leaves the compiled result the same therefore selects nothing.

## 2. Reading a class

```java
package com.shop.pricing;              // like a Python package; matches the folder

public class Discount {                // like: class Discount:
    private final int percent;         // a typed attribute that cannot be reassigned

    public Discount(int percent) {     // the constructor, like __init__
        if (percent < 0 || percent > PriceRules.MAX_DISCOUNT_PERCENT) {
            throw new IllegalArgumentException("Invalid discount: " + percent);  // raise
        }
        this.percent = percent;        // self.percent = percent
    }

    public int apply(int cents) {      // returns an int; types are always written
        return cents - cents * percent / 100;   // int / int drops the fraction
    }
}
```

| Java | Python idea |
|---|---|
| `new Discount(10)` | `Discount(10)` |
| `static` method | `@staticmethod` |
| `null` | `None` |
| `throw` / `try` / `catch` | `raise` / `try` / `except` |
| `cents -> "unsupported"` | `lambda cents: "unsupported"` |
| `record OrderLine(...)` | a frozen `@dataclass` |
| `@Override`, `@Test` | annotations: labels that tools read, a little like decorators |

The full name of a class is package plus name: `com.shop.pricing.Discount`.

## 3. Class loading: the idea behind TestScope

The JVM does not load all classes at the start. It loads a class **when it is first needed**, for example when an object is created or a static method is called. Python does something similar when `import` runs.

Two consequences:

1. **A class must be loaded before any of its code can run.** So if a test never loaded `Discount`, no code in `Discount` ran in that test.
2. The JVM can write a log line for every class it loads, with the option `-Xlog:class+load`. That log lists the classes whose code the test *could* have run. Loaded does not mean executed, and copied constants (section 4) do not appear. TestScope adds no code to the project to get it.

A **static initialiser** runs once, when the class is first used. `TaxTable` reads its file this way. If two tests share one JVM, only the first triggers it. TestScope gives every test class its own JVM while recording, so both tests show the dependency.

## 4. Constants are copied

```java
public static final int FREE_SHIPPING_FROM = 5000;   // in PriceRules
```

The compiler copies the number 5000 into every class that uses it. This applies to `static final` numbers, booleans and strings whose value is known when compiling. At run time `Shipping` contains 5000 and never loads `PriceRules`.

- A tool that only looks at loaded classes would say `ShippingTest` does not depend on `PriceRules`.
- TestScope recompiles everything. `Shipping.class` now contains 6000, so **its** fingerprint changes, and the two tests that load `Shipping` run: `ShippingTest` and `InvoiceTest`.

This is the best single example of why TestScope compares compiled classes.

## 5. Interfaces, inheritance and overriding

- **Interface** (`PaymentMethod`): a list of methods a class promises to have. A **default method** is one the interface already implements.
- **Inheritance** (`class CardPayment extends BasePayment`): like `class CardPayment(BasePayment)`.
- **Overriding**: the subclass supplies its own version of a method. Which version runs is decided at run time.

Predicting that from source is hard. TestScope does not predict it. To load `CashPayment`, the JVM must also load `BasePayment` and `PaymentMethod`, so all three are in the log. If someone adds an override to `CashPayment`, its class file changes and its test runs.

## 6. Reflection

```java
Class.forName("com.shop.plugin." + format + "Exporter")
```

This finds a class from text, like Python's `importlib.import_module` with `getattr`. A source search for "CsvExporter" would not find this use, but the load log does.

Reflection also explains rule R07. `load("Json")` fails today because `JsonExporter` does not exist. If someone adds it, the result changes although no old class did. So **a new production class makes TestScope run everything**.

## 7. Maven in five minutes

Maven is roughly `pip` plus a build tool. Its settings are in `pom.xml`.

```text
pom.xml                    name, dependencies, plugins
src/main/java              production code
src/main/resources         files the program reads
src/test/java              tests
src/test/resources         files the tests read
target/                    everything Maven produces; safe to delete
  classes/  test-classes/  compiled files
  surefire-reports/        test results as XML
```

| Command | Meaning |
|---|---|
| `mvn clean` | Delete `target/` |
| `mvn test` | Compile everything and run all tests |
| `mvn test -Dtest=DiscountTest` | Run one test class |
| `mvn clean process-test-classes` | Compile everything from scratch, run nothing |

- A **plugin** does each piece of work. **Surefire** is the plugin that runs tests. It starts a separate JVM for them, which is called a fork.
- **Dependencies** are downloaded as `.jar` files (zip files of classes) into `~/.m2`. The list of jars and folders the JVM searches is the **classpath**.
- `argLine` in the pom sets options for the test JVM. TestScope passes its logging option through the environment variable `JAVA_TOOL_OPTIONS` instead, because a project may already use `argLine`, and because child processes inherit environment variables.

## 8. JUnit 5

```java
class DiscountTest {
    @Test                                   // marks a test method
    void reducesThePrice() {
        assertEquals(900, new Discount(10).apply(1000));   // expected first, then actual
    }
}
```

| JUnit | pytest |
|---|---|
| `@Test` | a function named `test_...` |
| `assertThrows(X.class, () -> code)` | `with pytest.raises(X)` |
| `@BeforeEach` | a fixture that runs before each test |
| `@ParameterizedTest` | `@pytest.mark.parametrize` |
| `@Nested` class | a test class inside another |

By default Surefire treats classes named `Test*`, `*Test`, `*Tests` and `*TestCase` as tests.

## 9. Other words in these documents

| Word | Meaning |
|---|---|
| Parent pom | A `pom.xml` that others inherit settings from |
| Multi-module | One Maven project made of several smaller ones |
| SNAPSHOT | A version that is still changing, so the same name can mean different content |
| Failsafe | A Maven plugin like Surefire, for slower integration tests |
| Classpath scanning | A library reads all class files to find some, for example those with an annotation. It can read a class without loading it |
| `package-info`, `module-info` | Special files that describe a package or a module |
| JaCoCo | A tool that measures which lines ran. It inserts small markers, called probes, into the code. If an exception jumps past a marker, code that ran can be reported as missed |
| Flaky test | A test that sometimes passes and sometimes fails without a code change |

## 10. What to learn, in order

About one day of study, not a Java course:

1. Sections 1 to 4 here. Then change a number in `Discount.java`, run `mvn test`, and read the failure.
2. Run `java -Xlog:class+load --version` and look at the output.
3. Explain the constant example aloud without notes.
4. Read [Sample project](SAMPLE_PROJECT.md) and match each class to its edge case.
5. Read one real log: `testscope record` deletes its logs, so create one by hand with the command in [Sample project](SAMPLE_PROJECT.md#see-a-load-log-yourself).

**How to describe your level honestly:** "I built the tool in Python. I can read Java and explain class loading, compilation, Maven and JUnit, because the tool depends on them. I have not written production Java." Do not list Java as a skill until you have written some yourself.
