<?php

use core_external\external_multiple_structure;
use core_external\external_single_structure;

[, $root, $dataroot] = $argv;
$wanted = array_slice($argv, 3);

define('CLI_SCRIPT', true);
define('ABORT_AFTER_CONFIG', true);
define('SITEID', 1);
define('SYSCONTEXTID', 1);
error_reporting(E_ALL & ~E_DEPRECATED);

$CFG = (object) [
    'dbtype' => 'pgsql',
    'dblibrary' => 'native',
    'dbhost' => '',
    'dbname' => '',
    'dbuser' => '',
    'dbpass' => '',
    'prefix' => 'mdl_',
    'wwwroot' => 'http://localhost',
    'dataroot' => $dataroot,
    'admin' => 'admin',
    'lang' => 'en',
    'directorypermissions' => 02777,
];
ob_start();
require "$root/lib/setup.php";
set_exception_handler(function ($error) {
    fwrite(STDERR, "$error\n");
    exit(1);
});
$DB = new class {
    public function __call($name, $arguments) {
        return null;
    }
};
foreach (['setuplib', 'moodlelib', 'weblib', 'dmllib', 'sessionlib', 'blocklib'] as $library) {
    require_once "$root/lib/$library.php";
}

function describe($description) {
    $node = ['optional' => $description->required === VALUE_OPTIONAL, 'null' => $description->allownull];
    if ($description instanceof external_multiple_structure) {
        return $node + ['items' => describe($description->content)];
    }
    if ($description instanceof external_single_structure) {
        return $node + ['fields' => array_map('describe', $description->keys)];
    }
    return $node + ['type' => $description->type];
}

$definitions = [];
foreach (new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS)) as $file) {
    if (str_ends_with($file->getPathname(), '/db/services.php')) {
        $functions = [];
        require $file->getPathname();
        $definitions += $functions;
    }
}

$result = [];
foreach ($wanted as $name) {
    $definition = $definitions[$name];
    if (!empty($definition['classpath'])) {
        require_once "$root/{$definition['classpath']}";
    }
    $returns = ($definition['methodname'] ?? 'execute') . '_returns';
    $result[$name] = describe($definition['classname']::$returns());
}
ob_end_clean();
echo json_encode($result, JSON_THROW_ON_ERROR);
