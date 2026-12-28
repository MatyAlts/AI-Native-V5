## ADDED Requirements

### Requirement: Los paneles distinguen tres estados de la cadena
Las pantallas que muestran el resultado de verificar un episodio SHALL distinguir cadena íntegra, cadena con huecos registrados y cadena inválida según `estado_cadena`. Una cadena con huecos registrados MUST NOT mostrarse como cadena rota.

#### Scenario: Cadena con huecos registrados en Auditoría
- **WHEN** la verificación devuelve `estado_cadena` igual a `con_huecos_registrados`
- **THEN** la tarjeta es ámbar, dice «Cadena con huecos registrados», lista cada hueco con su seq, causa, fecha y registro, y aclara que no es una adulteración

#### Scenario: Cadena con huecos registrados en la línea de tiempo
- **WHEN** el docente verifica un episodio con huecos registrados
- **THEN** la línea dice «Cadena con huecos registrados», la cantidad de eventos y cuántos faltan, en ámbar, con la aclaración debajo

#### Scenario: Falta un evento sin registro
- **WHEN** la verificación devuelve `estado_cadena` igual a `invalida`
- **THEN** las dos pantallas muestran «Cadena rota» en rojo, como hoy

#### Scenario: Cadena íntegra
- **WHEN** la verificación devuelve `estado_cadena` igual a `integra`
- **THEN** las dos pantallas muestran «Cadena íntegra» en verde, como hoy

#### Scenario: Respuesta sin estado de cadena
- **WHEN** la respuesta no trae `estado_cadena`
- **THEN** la pantalla decide por `valid`, como hoy
